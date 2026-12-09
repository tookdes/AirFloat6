/* iOS 6 RemoteIO backend, included once by audio_coreaudio.c. MIT. */
#ifndef AF6_REMOTEIO_TEST
#include "audio.h"
#include "common.h"
#include <AudioToolbox/AudioToolbox.h>
#include <CoreFoundation/CoreFoundation.h>
#endif
#include "af6_clock.h"
#include "af6_ringbuf.h"
#include "af6_evidence.h"
#include <fcntl.h>
#include <inttypes.h>
#include <limits.h>
#include <math.h>
#include <stdio.h>
#include <unistd.h>
#include <sys/resource.h>

/* Lock order: lifecycle -> buffer. Render ONLY tries buffer, never waits. */
static pthread_mutex_t lifecycle = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t session_ready = PTHREAD_COND_INITIALIZER;
static pthread_mutex_t buffer_lock = PTHREAD_MUTEX_INITIALIZER;
static AudioUnit output_unit;
static pthread_t session_thread;
static CFRunLoopRef session_loop;
static int session_state, session_started, closing, initialized, running, wanted, interrupted;
static unsigned rate, bpf, generation;
static int32_t encoded_format;
static int route_valid, latency_valid;
static double hardware_latency;
static char route_name[128] = "unknown";
static af6_ringbuf_t pcm, tags;
static uint8_t *pcm_storage, *tag_storage;
static uint64_t render_host_ns, rendered_frames, rendered_timed_frames;
static uint64_t input_timed_frames, underrun_frames;
static unsigned render_slice, timestamp_valid, last_misses;
static uint32_t lock_misses, malformed;
static unsigned interruptions, route_changes, start_errors, write_timeouts;
static unsigned unit_instances, render_probe_peak;
static uint64_t nonzero_render_callbacks;

typedef struct { int id; uint64_t auth, decrypted, decoded, classic; } af6_connection;
static pthread_mutex_t evidence_lock = PTHREAD_MUTEX_INITIALIZER;
static af6_connection evidence[32];
static unsigned evidence_count;
static uint64_t master_id, clock_sample_ns, clock_updates, previous_sample;

void af6_evidence_event(unsigned kind, int connection, uint64_t count) {
  pthread_mutex_lock(&evidence_lock);
  unsigned i;
  for (i = 0; i < evidence_count && evidence[i].id != connection; i++) {}
  if (i == evidence_count && i < 32) evidence[evidence_count++].id = connection;
  if (i < 32) {
    if (kind == AF6_AUTH) evidence[i].auth++;
    if (kind == AF6_DECRYPT) evidence[i].decrypted += count;
    if (kind == AF6_DECODE) evidence[i].decoded += count;
    if (kind == AF6_CLASSIC) evidence[i].classic += count;
  }
  pthread_mutex_unlock(&evidence_lock);
}
void af6_evidence_clock(uint64_t master, uint64_t sample) {
  pthread_mutex_lock(&evidence_lock);
  if (sample && sample != previous_sample) { clock_updates++; previous_sample = sample; }
  master_id = master; clock_sample_ns = sample;
  pthread_mutex_unlock(&evidence_lock);
}

/* All file/session/property operations run outside the audio callback. */
static void write_status(void) {
  const char *path = getenv("AF6_STATUS_PATH"), *id = getenv("AF6_RUN_ID");
  if (!path || !id || strspn(id, "0123456789TZ-abcdef") != strlen(id)) return;
  char temp[PATH_MAX];
  if (snprintf(temp, sizeof(temp), "%s.tmp", path) >= (int)sizeof(temp)) return;
  int fd = open(temp, O_WRONLY | O_CREAT | O_TRUNC, 0600);
  if (fd < 0) return;
  FILE *file = fdopen(fd, "w");
  if (!file) { close(fd); return; }
  pthread_mutex_lock(&lifecycle);
  pthread_mutex_lock(&buffer_lock);
  __typeof__(rate) saved_rate = rate;
  __typeof__(running) saved_running = running;
  __typeof__(route_valid) saved_route_valid = route_valid;
  __typeof__(latency_valid) saved_latency_valid = latency_valid;
  __typeof__(hardware_latency) saved_hardware_latency = hardware_latency;
  __typeof__(timestamp_valid) saved_timestamp_valid = timestamp_valid;
  __typeof__(render_host_ns) saved_render_host_ns = render_host_ns;
  __typeof__(rendered_frames) saved_rendered_frames = rendered_frames;
  __typeof__(rendered_timed_frames) saved_rendered_timed_frames = rendered_timed_frames;
  __typeof__(input_timed_frames) saved_input_timed_frames = input_timed_frames;
  __typeof__(underrun_frames) saved_underrun_frames = underrun_frames;
  __typeof__(interruptions) saved_interruptions = interruptions;
  __typeof__(route_changes) saved_route_changes = route_changes;
  __typeof__(start_errors) saved_start_errors = start_errors;
  __typeof__(write_timeouts) saved_write_timeouts = write_timeouts;
  unsigned saved_instances = unit_instances, saved_peak = render_probe_peak;
  uint64_t saved_nonzero = nonzero_render_callbacks;
  unsigned saved_misses = __atomic_load_n(&lock_misses, __ATOMIC_RELAXED);
  unsigned saved_malformed = __atomic_load_n(&malformed, __ATOMIC_RELAXED);
  pthread_mutex_unlock(&buffer_lock);
  pthread_mutex_unlock(&lifecycle);
  fprintf(file, "{\"schema\":1,\"run_id\":\"%s\",\"uid\":%u,\"backend\":\"remoteio\","
    "\"now_ns\":%" PRIu64 ",\"rate\":%u,\"running\":%s,\"route_valid\":%s,"
    "\"latency_valid\":%s,\"hardware_latency_seconds\":%.9f,\"timestamp_valid\":%s,"
    "\"render_host_ns\":%" PRIu64 ",\"rendered_frames\":%" PRIu64 ","
    "\"rendered_timed_frames\":%" PRIu64 ",\"input_timed_frames\":%" PRIu64 ","
    "\"underrun_frames\":%" PRIu64 ",\"lock_misses\":%u,\"malformed_callbacks\":%u,"
    "\"interruptions\":%u,\"route_changes\":%u,\"start_errors\":%u,\"write_timeouts\":%u,",
    id, (unsigned)getuid(), af6_mach_now_ns(), saved_rate, saved_running ? "true":"false",
    saved_route_valid ? "true":"false", saved_latency_valid ? "true":"false", saved_hardware_latency,
    saved_timestamp_valid ? "true":"false", saved_render_host_ns, saved_rendered_frames, saved_rendered_timed_frames,
    saved_input_timed_frames, saved_underrun_frames, saved_misses,
    saved_malformed, saved_interruptions, saved_route_changes, saved_start_errors, saved_write_timeouts);
  fprintf(file, "\"unit_instances\":%u,\"render_probe_peak_s16\":%u,\"nonzero_render_callbacks\":%" PRIu64 ",",
    saved_instances, saved_peak, saved_nonzero);
  pthread_mutex_lock(&evidence_lock);
  fprintf(file, "\"master_id\":%" PRIu64 ",\"clock_sample_ns\":%" PRIu64
                ",\"clock_updates\":%" PRIu64 ",\"connections\":[", master_id, clock_sample_ns, clock_updates);
  for (unsigned i = 0; i < evidence_count; i++) {
    fprintf(file, "%s{\"id\":%d,\"auth_ok\":%" PRIu64 ",\"decrypted_packets\":%" PRIu64
      ",\"decoded_frames\":%" PRIu64 ",\"classic_decoded_frames\":%" PRIu64 "}", i ? ",":"", evidence[i].id, evidence[i].auth,
      evidence[i].decrypted, evidence[i].decoded, evidence[i].classic);
  }
  pthread_mutex_unlock(&evidence_lock);
  struct rusage usage;
  memset(&usage, 0, sizeof(usage)); getrusage(RUSAGE_SELF, &usage);
  fprintf(file, "],\"cpu_seconds\":%.6f}\n",
    usage.ru_utime.tv_sec + usage.ru_utime.tv_usec * 1e-6 +
    usage.ru_stime.tv_sec + usage.ru_stime.tv_usec * 1e-6);
  int failed = ferror(file);
  if (fclose(file)) failed = 1;
  if (!failed) rename(temp, path);
}

#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
static void refresh_route(void) { /* lifecycle held */
  CFStringRef route = NULL; UInt32 size = sizeof(route);
  route_valid = 0; latency_valid = 0;
  if (AudioSessionGetProperty(kAudioSessionProperty_AudioRoute, &size, &route) == noErr && route) {
    CFStringGetCString(route, route_name, sizeof(route_name), kCFStringEncodingUTF8);
    route_valid = strstr(route_name, "Speaker") || strstr(route_name, "Headphone") ||
                  strstr(route_name, "Headset") || strstr(route_name, "LineOut");
    CFRelease(route);
  }
  Float32 latency = 0; size = sizeof(latency);
  if (AudioSessionGetProperty(kAudioSessionProperty_CurrentHardwareOutputLatency, &size, &latency) == noErr &&
      isfinite(latency) && latency >= 0 && latency < 1) {
    hardware_latency = latency; latency_valid = 1;
  }
}
static void clear_buffer(void) { /* unit stopped; lifecycle held */
  pthread_mutex_lock(&buffer_lock);
  af6_ringbuf_reset(&pcm); af6_ringbuf_reset(&tags);
  timestamp_valid = 0; render_host_ns = 0; render_slice = 0; render_probe_peak = 0;
  generation++;
  pthread_mutex_unlock(&buffer_lock);
  if (initialized) AudioUnitReset(output_unit, kAudioUnitScope_Global, 0);
}
static int start_unit(void) {
  if (!running && wanted && initialized && !interrupted && !closing && route_valid) {
    OSStatus status = AudioSessionSetActive(true);
    if (!status) status = AudioOutputUnitStart(output_unit);
    if (status) { start_errors++; return -EIO; }
    running = 1;
  }
  return 0;
}
static void interruption_listener(void *unused, UInt32 state) {
  (void)unused;
  pthread_mutex_lock(&lifecycle);
  if (!closing && state == kAudioSessionBeginInterruption) {
    interruptions++; interrupted = 1;
    if (running) AudioOutputUnitStop(output_unit);
    running = 0; clear_buffer();
  } else if (!closing && state == kAudioSessionEndInterruption) {
    interrupted = 0;
    if (AudioSessionSetActive(true) == noErr) { refresh_route(); start_unit(); }
    else start_errors++;
  }
  pthread_mutex_unlock(&lifecycle);
}
static void route_listener(void *unused, AudioSessionPropertyID property, UInt32 size, const void *value) {
  (void)unused; (void)property; (void)size; (void)value;
  pthread_mutex_lock(&lifecycle);
  if (!closing) {
    route_changes++;
    if (running) AudioOutputUnitStop(output_unit);
    running = 0; clear_buffer(); refresh_route(); start_unit();
  }
  pthread_mutex_unlock(&lifecycle);
}
static void *session_worker(void *unused) {
  (void)unused;
  CFRunLoopRef loop = CFRunLoopGetCurrent();
  OSStatus status = AudioSessionInitialize(loop, kCFRunLoopDefaultMode, interruption_listener, NULL);
  UInt32 category = kAudioSessionCategory_MediaPlayback;
  if (!status) status = AudioSessionSetProperty(kAudioSessionProperty_AudioCategory, sizeof(category), &category);
  if (!status) status = AudioSessionAddPropertyListener(kAudioSessionProperty_AudioRouteChange, route_listener, NULL);
  if (!status) status = AudioSessionSetActive(true);
  pthread_mutex_lock(&lifecycle);
  session_loop = loop; session_state = status ? -1 : 1;
  if (!status) refresh_route();
  pthread_cond_broadcast(&session_ready);
  pthread_mutex_unlock(&lifecycle);
  uint64_t last_status = 0;
  for (;;) {
    pthread_mutex_lock(&lifecycle); int done = closing || status; pthread_mutex_unlock(&lifecycle);
    if (done) break;
    SInt32 result = CFRunLoopRunInMode(kCFRunLoopDefaultMode, 0.2, false);
    if (result == kCFRunLoopRunFinished) usleep(20000);
    uint64_t now = af6_mach_now_ns();
    if (now - last_status >= 250000000ULL) { write_status(); last_status = now; }
  }
  AudioSessionRemovePropertyListenerWithUserData(kAudioSessionProperty_AudioRouteChange, route_listener, NULL);
  AudioSessionSetActive(false);
  return NULL;
}
#pragma clang diagnostic pop

static OSStatus render_callback(void *unused, AudioUnitRenderActionFlags *flags,
    const AudioTimeStamp *stamp, UInt32 bus, UInt32 frames, AudioBufferList *data) {
  (void)unused; (void)bus;
  if (!data || data->mNumberBuffers != 1 || !data->mBuffers[0].mData || !bpf ||
      frames > data->mBuffers[0].mDataByteSize / bpf || data->mBuffers[0].mNumberChannels != 2) {
    if (data) for (UInt32 i = 0; i < data->mNumberBuffers; i++)
      if (data->mBuffers[i].mData) memset(data->mBuffers[i].mData, 0, data->mBuffers[i].mDataByteSize);
    __atomic_add_fetch(&malformed, 1, __ATOMIC_RELAXED);
    return kAudio_ParamError;
  }
  uint8_t *out = data->mBuffers[0].mData;
  size_t bytes = (size_t)frames * bpf;
  if (pthread_mutex_trylock(&buffer_lock) != 0) {
    memset(out, 0, bytes);
    if (flags) *flags |= kAudioUnitRenderAction_OutputIsSilence;
    __atomic_add_fetch(&lock_misses, 1, __ATOMIC_RELAXED);
    return noErr;
  }
  size_t copied = af6_ringbuf_read(&pcm, out, bytes), real = copied / bpf;
  /* Inspect at most 128 stereo frames; never record PCM or do file/API work here. */
  render_probe_peak = 0;
  size_t probe = copied / sizeof(int16_t); if (probe > 256) probe = 256;
  for (size_t i = 0; i < probe; i++) {
    int16_t sample; memcpy(&sample, out + i * sizeof(sample), sizeof(sample));
    unsigned magnitude = sample < 0 ? -(int)sample : sample;
    if (magnitude > render_probe_peak) render_probe_peak = magnitude;
  }
  if (render_probe_peak) nonzero_render_callbacks++;
  if (flags) {
    *flags &= ~kAudioUnitRenderAction_OutputIsSilence;
    if (!copied) *flags |= kAudioUnitRenderAction_OutputIsSilence;
  }
  rendered_timed_frames += af6_ringbuf_count_read(&tags, real);
  rendered_frames += frames; underrun_frames += frames - real;
  render_slice = frames;
  timestamp_valid = stamp && (stamp->mFlags & kAudioTimeStampHostTimeValid) &&
    af6_ticks_to_ns(stamp->mHostTime, af6_timebase.numer, af6_timebase.denom, &render_host_ns) == 0;
  last_misses = __atomic_load_n(&lock_misses, __ATOMIC_RELAXED);
  pthread_mutex_unlock(&buffer_lock);
  if (copied < bytes) memset(out + copied, 0, bytes - copied);
  return noErr;
}
static int init(int argc, char **argv) {
  (void)argc; (void)argv;
  af6_mach_now_ns(); /* Initialize timebase before the first real-time callback. */
  config.audio_backend_buffer_desired_length = 0.35;
  config.audio_backend_buffer_interpolation_threshold_in_seconds = 0.02;
  config.audio_backend_latency_offset = 0;
  parse_audio_options("coreaudio", (1 << SPS_FORMAT_S16_LE),
    (1 << SPS_RATE_44100) | (1 << SPS_RATE_48000), (1 << 2));
  pthread_mutex_lock(&lifecycle);
  closing = 0; session_state = 0;
  if (pthread_create(&session_thread, NULL, session_worker, NULL)) die("RemoteIO session thread failed");
  session_started = 1;
  while (!session_state) pthread_cond_wait(&session_ready, &lifecycle);
  int failed = session_state < 0;
  pthread_mutex_unlock(&lifecycle);
  if (failed) die("RemoteIO audio session initialization failed");
  debug(1, "coreaudio-ios6: audio session run loop active; output created per session.");
  return 0;
}
static int create_unit(void) { /* lifecycle held */
  AudioComponentDescription desc = {kAudioUnitType_Output, kAudioUnitSubType_RemoteIO,
                                    kAudioUnitManufacturer_Apple, 0, 0};
  AudioComponent component = AudioComponentFindNext(NULL, &desc);
  if (!component || AudioComponentInstanceNew(component, &output_unit)) {
    output_unit = NULL; debug(1, "coreaudio-ios6: RemoteIO creation failed"); return -EIO;
  }
  AURenderCallbackStruct callback = {render_callback, NULL};
  if (AudioUnitSetProperty(output_unit, kAudioUnitProperty_SetRenderCallback, kAudioUnitScope_Input,
      0, &callback, sizeof(callback))) {
    AudioComponentInstanceDispose(output_unit); output_unit = NULL;
    debug(1, "coreaudio-ios6: RemoteIO render callback setup failed"); return -EIO;
  }
  unit_instances++;
  return 0;
}
static int prepare(void) { return 0; }
static int32_t get_configuration(unsigned channels, unsigned hz, unsigned format) {
  return search_for_suitable_configuration(channels, hz, format, NULL);
}
static int configure(int32_t encoded, char **map) {
  if (map) *map = NULL;
  unsigned hz = RATE_FROM_ENCODED_FORMAT(encoded), channels = CHANNELS_FROM_ENCODED_FORMAT(encoded);
  if (FORMAT_FROM_ENCODED_FORMAT(encoded) != SPS_FORMAT_S16_LE || channels != 2 ||
      (hz != 44100 && hz != 48000)) return -EINVAL;
  pthread_mutex_lock(&lifecycle);
  if (initialized && encoded_format == encoded) { pthread_mutex_unlock(&lifecycle); return 0; }
  if (running) AudioOutputUnitStop(output_unit);
  running = 0; wanted = 0; clear_buffer();
  if (initialized) AudioUnitUninitialize(output_unit);
  initialized = 0; encoded_format = 0;
  if (output_unit) AudioComponentInstanceDispose(output_unit);
  output_unit = NULL;
  if (AudioSessionSetActive(true) != noErr) { start_errors++; pthread_mutex_unlock(&lifecycle); return -EIO; }
  if (create_unit()) { start_errors++; pthread_mutex_unlock(&lifecycle); return -EIO; }
  AudioStreamBasicDescription format = {hz, kAudioFormatLinearPCM,
    kAudioFormatFlagIsSignedInteger | kAudioFormatFlagIsPacked, 4, 1, 4, 2, 16, 0};
  OSStatus error = AudioUnitSetProperty(output_unit, kAudioUnitProperty_StreamFormat,
    kAudioUnitScope_Input, 0, &format, sizeof(format));
  if (!error) error = AudioUnitInitialize(output_unit);
  if (error) { pthread_mutex_unlock(&lifecycle); return -EIO; }
  initialized = 1;
  uint8_t *new_pcm = malloc((size_t)hz * 4), *new_tags = malloc(hz);
  if (!new_pcm || !new_tags) die("RemoteIO buffer allocation failed");
  pthread_mutex_lock(&buffer_lock);
  free(pcm_storage); free(tag_storage); pcm_storage = new_pcm; tag_storage = new_tags;
  bpf = 4; rate = hz;
  af6_ringbuf_init(&pcm, pcm_storage, (size_t)hz * 4);
  af6_ringbuf_init(&tags, tag_storage, hz);
  pthread_mutex_unlock(&buffer_lock);
  encoded_format = encoded; refresh_route();
  debug(1, "coreaudio-ios6: configured RemoteIO %u Hz, stereo S16_LE, route %s, hardware latency %.6f s.",
    rate, route_name, hardware_latency);
  pthread_mutex_unlock(&lifecycle);
  return 0;
}
static int play(void *data, int samples, int sample_type, uint32_t timestamp, uint64_t playtime) {
  (void)timestamp; (void)playtime;
  if (!data || samples <= 0) return samples ? -EINVAL : 0;
  uint64_t deadline = af6_mach_now_ns() + 1000000000ULL;
  pthread_mutex_lock(&lifecycle); unsigned initial_generation = generation; pthread_mutex_unlock(&lifecycle);
  size_t remaining = (size_t)samples; const uint8_t *source = data;
  while (remaining) {
    pthread_mutex_lock(&lifecycle);
    int error = closing || initial_generation != generation ? -ECANCELED :
      interrupted ? -EINTR : (!initialized || !route_valid) ? -ENODEV : 0;
    if (error) { pthread_mutex_unlock(&lifecycle); return error; }
    pthread_mutex_lock(&buffer_lock);
    size_t frames = (pcm.capacity - pcm.occupancy) / bpf;
    if (frames > remaining) frames = remaining;
    af6_ringbuf_write(&pcm, source, frames * bpf);
    af6_ringbuf_fill(&tags, sample_type == play_samples_are_timed, frames);
    if (sample_type == play_samples_are_timed) input_timed_frames += frames;
    pthread_mutex_unlock(&buffer_lock);
    source += frames * bpf; remaining -= frames;
    wanted = 1; error = start_unit();
    pthread_mutex_unlock(&lifecycle);
    if (error) return error;
    if (remaining) {
      if (af6_mach_now_ns() >= deadline) {
        pthread_mutex_lock(&lifecycle); write_timeouts++; pthread_mutex_unlock(&lifecycle);
        return -ETIMEDOUT;
      }
      usleep(2000); /* Only the producer waits; first partial block already starts the unit. */
    }
  }
  return 0;
}
static int delay(long *value) {
  if (!value) return -EINVAL;
  pthread_mutex_lock(&lifecycle);
  if (!initialized || !route_valid || !latency_valid || interrupted || closing) {
    pthread_mutex_unlock(&lifecycle); return -ENODEV;
  }
  pthread_mutex_lock(&buffer_lock);
  uint64_t frames = pcm.occupancy / bpf, host = render_host_ns;
  unsigned slice = render_slice, valid = timestamp_valid;
  int stale = running && (!valid || last_misses != __atomic_load_n(&lock_misses, __ATOMIC_RELAXED));
  pthread_mutex_unlock(&buffer_lock);
  uint64_t now = af6_mach_now_ns();
  if (running && valid) {
    uint64_t end = host + (uint64_t)slice * 1000000000ULL / rate;
    if (now > end + 1000000000ULL) stale = 1;
    if (end > now && end - now < 1000000000ULL) frames += (end - now) * rate / 1000000000ULL;
  }
  /* Timestamp + queue + measured hardware latency. Acoustic calibration is still required. */
  frames += (uint64_t)(hardware_latency * rate + 0.5);
  pthread_mutex_unlock(&lifecycle);
  if (stale) return -EAGAIN;
  if (frames > LONG_MAX) return -EOVERFLOW;
  *value = (long)frames; return 0;
}
static void flush(void) {
  pthread_mutex_lock(&lifecycle);
  if (running) AudioOutputUnitStop(output_unit);
  running = 0; clear_buffer(); start_unit();
  pthread_mutex_unlock(&lifecycle);
}
static void stop(void) {
  pthread_mutex_lock(&lifecycle);
  wanted = 0;
  if (running) AudioOutputUnitStop(output_unit);
  running = 0; clear_buffer();
  if (initialized) AudioUnitUninitialize(output_unit);
  initialized = 0; encoded_format = 0;
  if (output_unit) AudioComponentInstanceDispose(output_unit);
  output_unit = NULL;
  /* Release the route so other apps can resume audio between sessions. */
  AudioSessionSetActive(false);
  pthread_mutex_unlock(&lifecycle);
}
static void deinit(void) {
  pthread_mutex_lock(&lifecycle);
  closing = 1; wanted = 0;
  if (running) AudioOutputUnitStop(output_unit);
  running = 0;
  if (initialized) AudioUnitUninitialize(output_unit);
  initialized = 0;
  if (output_unit) AudioComponentInstanceDispose(output_unit);
  output_unit = NULL;
  if (session_loop) CFRunLoopStop(session_loop);
  pthread_mutex_unlock(&lifecycle);
  if (session_started) pthread_join(session_thread, NULL);
  session_started = 0; session_loop = NULL;
  write_status();
  pthread_mutex_lock(&buffer_lock);
  free(pcm_storage); free(tag_storage); pcm_storage = tag_storage = NULL;
  af6_ringbuf_init(&pcm, NULL, 0); af6_ringbuf_init(&tags, NULL, 0);
  rate = bpf = 0; encoded_format = 0;
  pthread_mutex_unlock(&buffer_lock);
}
audio_output audio_coreaudio = {.name="coreaudio", .init=init, .deinit=deinit, .prepare=prepare,
  .get_configuration=get_configuration, .configure=configure, .stop=stop,
  .flush=flush, .delay=delay, .play=play};

#import <Foundation/Foundation.h>
#import <AVFoundation/AVFoundation.h>
#import <AudioToolbox/AudioToolbox.h>
#include "probe_core.h"
#include <errno.h>
#include <inttypes.h>
#include <math.h>
#include <mach/mach_time.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/sysctl.h>
#include <sys/utsname.h>
#include <unistd.h>

static volatile sig_atomic_t stop_requested;
static void request_stop(int sig) { (void)sig; stop_requested = 1; }

typedef struct {
    int16_t *tone;
    uint32_t tone_frames, cursor, malformed_buffers;
    mach_timebase_info_data_t timebase;
    uint64_t total_frames;
    af_snapshot rendered;
} AFRenderState;

static OSStatus render_tone(void *ctx, AudioUnitRenderActionFlags *flags,
    const AudioTimeStamp *stamp, UInt32 bus, UInt32 frames, AudioBufferList *buffers) {
    (void)flags; (void)bus;
    AFRenderState *s = ctx;
    if (!buffers || buffers->mNumberBuffers != 1 ||
        !buffers->mBuffers[0].mData || buffers->mBuffers[0].mDataByteSize < frames * 4U) {
        __atomic_fetch_add(&s->malformed_buffers, 1, __ATOMIC_RELAXED);
        if (buffers) for (UInt32 i = 0; i < buffers->mNumberBuffers; i++)
            if (buffers->mBuffers[i].mData) memset(buffers->mBuffers[i].mData, 0, buffers->mBuffers[i].mDataByteSize);
        return noErr;
    }
    int16_t *dst = buffers->mBuffers[0].mData;
    UInt32 left = frames;
    while (left) {
        UInt32 n = s->tone_frames - s->cursor;
        if (n > left) n = left;
        memcpy(dst, s->tone + 2 * s->cursor, n * 4U);
        s->cursor = (s->cursor + n) % s->tone_frames;
        dst += n * 2U; left -= n;
    }
    s->total_frames += frames;
    /* Capture actual callback host time separately from control-thread heartbeat time. */
    uint64_t host_ns = 0;
    int valid = stamp && (stamp->mFlags & kAudioTimeStampHostTimeValid) &&
        !af_ticks_to_ns(stamp->mHostTime, s->timebase.numer, s->timebase.denom, &host_ns);
    af_sample sample = {valid ? 1U:0U, host_ns, s->total_frames};
    af_snapshot_write(&s->rendered, &sample);
    return noErr;
}

@interface AFProbeObserver : NSObject {
@public
    uint32_t interruption_count;
    uint32_t route_change_count;
}
- (void)interruption:(NSNotification *)notification;
- (void)routeChange:(NSNotification *)notification;
@end
@implementation AFProbeObserver
- (void)interruption:(NSNotification *)notification {
    (void)notification; __atomic_fetch_add(&interruption_count, 1, __ATOMIC_RELAXED);
}
- (void)routeChange:(NSNotification *)notification {
    (void)notification; __atomic_fetch_add(&route_change_count, 1, __ATOMIC_RELAXED);
}
@end

static int emit(NSDictionary *value, const char *path) {
    NSError *error = nil;
    NSData *data = [NSJSONSerialization dataWithJSONObject:value options:0 error:&error];
    if (!data) { fprintf(stderr, "JSON serialization failed\n"); return EIO; }
    NSString *text = [[[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding] autorelease];
    return af_write_result(path, [text UTF8String]);
}
static NSArray *output_routes(AVAudioSession *session) {
    NSMutableArray *ports = [NSMutableArray array];
    for (AVAudioSessionPortDescription *port in [[session currentRoute] outputs])
        [ports addObject:[NSDictionary dictionaryWithObjectsAndKeys:[port portType] ?: @"unknown", @"type",
                         [port portName] ?: @"unknown", @"name", nil]];
    return ports;
}
static int audio_probe(unsigned seconds, double rate, const char *path) {
    if (seconds < 2 || seconds > 7200 || (rate != 44100 && rate != 48000) || !path) return EINVAL;
    NSMutableDictionary *report = [NSMutableDictionary dictionaryWithObjectsAndKeys:
        @1, @"schema", @"audio", @"test", @NO, @"passed", @"starting", @"completion",
        [NSNumber numberWithUnsignedInt:geteuid()], @"uid", [NSNumber numberWithUnsignedInt:seconds], @"requested_seconds", [NSNumber numberWithDouble:rate], @"requested_rate",
        @"required", @"human_observation", @"mach_absolute_time", @"clock", nil];
    int error = emit(report, path);
    if (error) return error;
    AVAudioSession *session = [AVAudioSession sharedInstance];
    NSError *session_error = nil;
    AudioUnit unit = NULL;
    AFRenderState state; memset(&state, 0, sizeof(state));
    mach_timebase_info(&state.timebase);
    AFProbeObserver *observer = [[AFProbeObserver alloc] init];
    NSNotificationCenter *center = [NSNotificationCenter defaultCenter];
    [center addObserver:observer selector:@selector(interruption:) name:AVAudioSessionInterruptionNotification object:session];
    [center addObserver:observer selector:@selector(routeChange:) name:AVAudioSessionRouteChangeNotification object:session];
    OSStatus status = noErr;
    BOOL initialized = NO, started = NO, active = NO;
    NSString *stage = @"session";
    if (![session setCategory:AVAudioSessionCategoryPlayback error:&session_error]) { error = EIO; goto cleanup; }
    if (![session setPreferredSampleRate:rate error:&session_error] ||
        ![session setPreferredIOBufferDuration:0.02 error:&session_error] ||
        ![session setActive:YES error:&session_error]) { error = EIO; goto cleanup; }
    active = YES;
    [report setObject:output_routes(session) forKey:@"initial_routes"];
    stage = @"remoteio";
    {
        AudioComponentDescription desc = {kAudioUnitType_Output, kAudioUnitSubType_RemoteIO, kAudioUnitManufacturer_Apple, 0, 0};
        AudioComponent component = AudioComponentFindNext(NULL, &desc);
        if (!component) { error = ENODEV; goto cleanup; }
        status = AudioComponentInstanceNew(component, &unit);
        if (status) { error = EIO; goto cleanup; }
    }
    {
        AudioStreamBasicDescription format; memset(&format, 0, sizeof(format));
        format.mSampleRate = rate; format.mFormatID = kAudioFormatLinearPCM;
        format.mFormatFlags = kAudioFormatFlagIsSignedInteger | kAudioFormatFlagIsPacked;
        format.mBytesPerPacket = format.mBytesPerFrame = 4;
        format.mFramesPerPacket = 1; format.mChannelsPerFrame = 2; format.mBitsPerChannel = 16;
        status = AudioUnitSetProperty(unit, kAudioUnitProperty_StreamFormat, kAudioUnitScope_Input, 0, &format, sizeof(format));
        if (status) { error = EIO; goto cleanup; }
    }
    /* Precompute a quiet 440 Hz tone, 3% amplitude. Do not change system volume. */
    state.tone_frames = (uint32_t)rate;
    state.tone = calloc(state.tone_frames, 4);
    if (!state.tone) { error = ENOMEM; goto cleanup; }
    for (uint32_t i = 0; i < state.tone_frames; i++) {
        int16_t value = (int16_t)(983.0 * sin(2.0 * M_PI * 440.0 * i / rate));
        state.tone[i*2] = state.tone[i*2+1] = value;
    }
    {
        AURenderCallbackStruct callback = {render_tone, &state};
        status = AudioUnitSetProperty(unit, kAudioUnitProperty_SetRenderCallback, kAudioUnitScope_Input, 0, &callback, sizeof(callback));
        if (status) { error = EIO; goto cleanup; }
    }
    status = AudioUnitInitialize(unit);
    if (status) { error = EIO; goto cleanup; }
    initialized = YES;
    status = AudioOutputUnitStart(unit);
    if (status) { error = EIO; goto cleanup; }
    started = YES; stage = @"rendering";
    {
        uint64_t begin = af_now_ns(), last_progress = begin, last_frames = 0, max_stall = 0;
        unsigned heartbeat = 0;
        while (!stop_requested && af_now_ns() - begin < seconds * 1000000000ULL) {
            NSAutoreleasePool *pool = [[NSAutoreleasePool alloc] init];
            uint64_t step_start = af_now_ns();
            [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.1]];
            uint64_t step_elapsed = af_now_ns() - step_start;
            if (step_elapsed < 100000000ULL) usleep((useconds_t)((100000000ULL-step_elapsed)/1000));
            uint64_t now = af_now_ns();
            af_sample sample = {0,0,0}; af_snapshot_read(&state.rendered, &sample);
            uint64_t gap = now - last_progress;
            if (gap > max_stall) max_stall = gap;
            if (sample.frames != last_frames) { last_progress = now; last_frames = sample.frames; }
            unsigned elapsed = (unsigned)((now - begin) / 1000000000ULL);
            if (elapsed >= heartbeat) {
                heartbeat = elapsed + 1;
                [report setObject:@"running" forKey:@"completion"];
                [report setObject:[NSNumber numberWithUnsignedInt:elapsed] forKey:@"elapsed_seconds"];
                [report setObject:[NSNumber numberWithUnsignedLongLong:sample.frames] forKey:@"rendered_frames"];
                [report setObject:[NSNumber numberWithBool:sample.generation == 1] forKey:@"valid_render_host_time"];
                [report setObject:[NSNumber numberWithUnsignedLongLong:sample.time_ns] forKey:@"last_render_host_ns"];
                [report setObject:[NSNumber numberWithUnsignedLongLong:now] forKey:@"reported_at_monotonic_ns"];
                [report setObject:[NSNumber numberWithUnsignedLongLong:max_stall] forKey:@"max_progress_stall_ns"];
                [report setObject:[NSNumber numberWithDouble:[session sampleRate]] forKey:@"device_sample_rate"];
                [report setObject:[NSNumber numberWithDouble:[session outputLatency]] forKey:@"output_latency_seconds"];
                [report setObject:[NSNumber numberWithDouble:[session IOBufferDuration]] forKey:@"io_buffer_seconds"];
                [report setObject:output_routes(session) forKey:@"last_routes"];
                error = emit(report, path);
            }
            [pool release];
            if (error || gap > 5000000000ULL) { if (!error) error = ETIMEDOUT; break; }
        }
        af_sample final_sample = {0,0,0}; af_snapshot_read(&state.rendered, &final_sample);
        if (stop_requested && !error) error = ECANCELED;
        if (!error && (final_sample.generation != 1 || final_sample.frames < (uint64_t)(rate * seconds * 0.8) ||
            __atomic_load_n(&state.malformed_buffers, __ATOMIC_RELAXED) || max_stall > 1000000000ULL ||
            __atomic_load_n(&observer->interruption_count, __ATOMIC_RELAXED))) error = EIO;
        [report setObject:[NSNumber numberWithUnsignedLongLong:final_sample.frames] forKey:@"rendered_frames"];
        [report setObject:[NSNumber numberWithUnsignedInt:(unsigned)((af_now_ns()-begin)/1000000000ULL)] forKey:@"elapsed_seconds"];
    }
cleanup:
    if (started) AudioOutputUnitStop(unit);
    if (initialized) AudioUnitUninitialize(unit);
    if (unit) AudioComponentInstanceDispose(unit);
    free(state.tone);
    [center removeObserver:observer];
    [report setObject:[NSNumber numberWithUnsignedInt:__atomic_load_n(&observer->interruption_count, __ATOMIC_RELAXED)] forKey:@"interruptions"];
    [report setObject:[NSNumber numberWithUnsignedInt:__atomic_load_n(&observer->route_change_count, __ATOMIC_RELAXED)] forKey:@"route_changes"];
    [observer release];
    if (active) [session setActive:NO error:NULL];
    [report setObject:[NSNumber numberWithBool:!error] forKey:@"passed"];
    [report setObject:error ? (stop_requested ? @"cancelled":@"failed"):@"completed" forKey:@"completion"];
    [report setObject:stage forKey:@"stage"];
    [report setObject:[NSNumber numberWithInt:error] forKey:@"errno"];
    [report setObject:[NSNumber numberWithInt:status] forKey:@"osstatus"];
    if (session_error) [report setObject:[session_error localizedDescription] forKey:@"session_error"];
    int output_error = emit(report, path);
    return output_error ? output_error:error;
}
static int system_probe(const char *path) {
    struct utsname u; memset(&u, 0, sizeof(u)); uname(&u);
    char machine[128] = {0}; size_t len = sizeof(machine);
    sysctlbyname("hw.machine", machine, &len, NULL, 0);
    NSString *product_version = [[NSDictionary dictionaryWithContentsOfFile:@"/System/Library/CoreServices/SystemVersion.plist"] objectForKey:@"ProductVersion"] ?: @"unknown";
    NSDictionary *result = [NSDictionary dictionaryWithObjectsAndKeys:@1,@"schema",@"system",@"test",
        [NSString stringWithUTF8String:u.sysname],@"sysname",[NSString stringWithUTF8String:u.release],@"kernel",
        [NSString stringWithUTF8String:machine],@"machine", product_version,@"product_version",[NSNumber numberWithUnsignedInt:geteuid()],@"uid",
        [NSNumber numberWithUnsignedLongLong:af_now_ns()],@"monotonic_ns",nil];
    return emit(result, path);
}
static unsigned parse_unsigned(const char *text) {
    char *end = NULL; errno = 0; unsigned long value = strtoul(text, &end, 10);
    if (errno || !text[0] || !end || *end || value > 100000) { fprintf(stderr,"Invalid integer: %s\n",text); exit(64); }
    return (unsigned)value;
}
int main(int argc, char **argv) {
    NSAutoreleasePool *pool = [[NSAutoreleasePool alloc] init];
    signal(SIGTERM, request_stop); signal(SIGINT, request_stop);
    if (argc < 2) { fprintf(stderr,"Usage: airfloat-ap2-probe system|ports|ports-drop-mobile|clock-shm|audio [--result PATH] [--seconds N] [--iterations N] [--rate 44100|48000]\n"); [pool drain]; return 64; }
    const char *path = NULL; unsigned seconds = 180, iterations = 1000, rate = 48000;
    for (int i = 2; i < argc; i++) {
        if (i+1 == argc) { fprintf(stderr,"Missing option value\n"); [pool drain]; return 64; }
        if (!strcmp(argv[i],"--result")) path = argv[++i];
        else if (!strcmp(argv[i],"--seconds")) seconds = parse_unsigned(argv[++i]);
        else if (!strcmp(argv[i],"--iterations")) iterations = parse_unsigned(argv[++i]);
        else if (!strcmp(argv[i],"--rate")) rate = parse_unsigned(argv[++i]);
        else { fprintf(stderr,"Unknown option: %s\n",argv[i]); [pool drain]; return 64; }
    }
    int error;
    if (!strcmp(argv[1],"system")) error = system_probe(path);
    else if (!strcmp(argv[1],"ports")) error = af_probe_ports(319, 2, path);
    else if (!strcmp(argv[1],"ports-drop-mobile")) error = af_probe_ports_drop_mobile(path);
    else if (!strcmp(argv[1],"clock-shm")) error = af_probe_shm(iterations, path);
    else if (!strcmp(argv[1],"audio")) error = audio_probe(seconds, rate, path);
    else { fprintf(stderr,"Unknown command\n"); error = EINVAL; }
    [pool drain]; return error ? 1:0;
}

/* Exercise the actual backend with fake AudioUnit hardware. MIT. */
#define AF6_REMOTEIO_TEST 1
#include <CoreFoundation/CoreFoundation.h>
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdarg.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <unistd.h>
#include <pthread.h>
typedef int OSStatus;
typedef uint32_t UInt32, AudioSessionPropertyID, AudioUnitRenderActionFlags;
typedef float Float32;
typedef double Float64;
typedef struct { int alive; } *AudioUnit;
typedef void *AudioComponent;
typedef struct { unsigned componentType,componentSubType,componentManufacturer,componentFlags,componentFlagsMask; } AudioComponentDescription;
typedef struct { double mSampleRate; unsigned mFormatID,mFormatFlags,mBytesPerPacket,mFramesPerPacket,mBytesPerFrame,mChannelsPerFrame,mBitsPerChannel,mReserved; } AudioStreamBasicDescription;
typedef struct { uint64_t mHostTime; unsigned mFlags; } AudioTimeStamp;
typedef struct { unsigned mNumberChannels,mDataByteSize; void *mData; } AudioBuffer;
typedef struct { unsigned mNumberBuffers; AudioBuffer mBuffers[1]; } AudioBufferList;
typedef OSStatus (*Render)(void*,AudioUnitRenderActionFlags*,const AudioTimeStamp*,UInt32,UInt32,AudioBufferList*);
typedef struct { Render inputProc; void *inputProcRefCon; } AURenderCallbackStruct;
typedef void (*RouteCallback)(void*, AudioSessionPropertyID, UInt32, const void*);
enum { kAudio_ParamError=-50, kAudioSessionBeginInterruption=1, kAudioSessionEndInterruption,
 kAudioSessionProperty_AudioRoute,kAudioSessionProperty_CurrentHardwareOutputLatency,
 kAudioSessionCategory_MediaPlayback,kAudioSessionProperty_AudioCategory,kAudioSessionProperty_AudioRouteChange,
 kAudioUnitScope_Global,kAudioUnitType_Output,kAudioUnitSubType_RemoteIO,kAudioUnitManufacturer_Apple,
 kAudioUnitProperty_SetRenderCallback,kAudioUnitScope_Input,kAudioFormatLinearPCM,
 kAudioFormatFlagIsSignedInteger=1,kAudioFormatFlagIsPacked=2,kAudioUnitProperty_StreamFormat=30,
 kAudioTimeStampHostTimeValid=1,kAudioUnitRenderAction_OutputIsSilence=16,
 SPS_FORMAT_S16_LE=1,SPS_RATE_44100=1,SPS_RATE_48000=2,play_samples_are_timed=0 };
#define RATE_FROM_ENCODED_FORMAT(x) ((unsigned)(x))
#define CHANNELS_FROM_ENCODED_FORMAT(x) 2
#define FORMAT_FROM_ENCODED_FORMAT(x) SPS_FORMAT_S16_LE
static struct { double audio_backend_buffer_desired_length,audio_backend_buffer_interpolation_threshold_in_seconds,audio_backend_latency_offset; } config;
typedef struct { const char *name; int (*init)(int,char**);void(*deinit)(void);int(*prepare)(void);
 int32_t(*get_configuration)(unsigned,unsigned,unsigned);int(*configure)(int32_t,char**);void(*stop)(void);
 void(*flush)(void);int(*delay)(long*);int(*play)(void*,int,int,uint32_t,uint64_t); } audio_output;
static void parse_audio_options(const char *a,int b,int c,int d){(void)a;(void)b;(void)c;(void)d;}
static int search_for_suitable_configuration(unsigned a,unsigned b,unsigned c,void*d){(void)a;(void)c;(void)d;return b;}
static void die(const char *s,...){fprintf(stderr,"%s\n",s);abort();}
static void debug(int n,const char*s,...){(void)n;(void)s;}
static CFRunLoopRef registered_loop;
static unsigned starts,resets,created,disposed;
static OSStatus AudioSessionInitialize(CFRunLoopRef loop,CFStringRef mode,void(*f)(void*,UInt32),void*p){(void)mode;(void)f;(void)p;registered_loop=loop;return 0;}
static OSStatus AudioSessionSetProperty(unsigned p,unsigned n,const void*v){(void)p;(void)n;(void)v;return 0;}
static OSStatus AudioSessionAddPropertyListener(unsigned p,RouteCallback c,void*v){(void)p;(void)c;(void)v;return 0;}
static OSStatus AudioSessionRemovePropertyListenerWithUserData(unsigned p,RouteCallback c,void*v){(void)p;(void)c;(void)v;return 0;}
static OSStatus AudioSessionSetActive(bool b){(void)b;return 0;}
static OSStatus AudioSessionGetProperty(unsigned p,unsigned*n,void*v){(void)n;if(p==kAudioSessionProperty_AudioRoute)*(CFStringRef*)v=CFRetain(CFSTR("Speaker"));else *(Float32*)v=.004;return 0;}
static AudioComponent AudioComponentFindNext(AudioComponent a,AudioComponentDescription*d){(void)a;(void)d;return(void*)1;}
static OSStatus AudioComponentInstanceNew(AudioComponent c,AudioUnit*u){(void)c;*u=calloc(1,sizeof(**u));created++;return 0;}
static OSStatus AudioComponentInstanceDispose(AudioUnit u){assert(u);disposed++;free(u);return 0;}
static OSStatus AudioOutputUnitStart(AudioUnit u){assert(u);__atomic_add_fetch(&starts,1,__ATOMIC_RELEASE);return 0;}
static OSStatus AudioOutputUnitStop(AudioUnit u){assert(u);return 0;}
static OSStatus AudioUnitReset(AudioUnit u,unsigned s,unsigned b){assert(u);(void)s;(void)b;resets++;return 0;}
static OSStatus AudioUnitInitialize(AudioUnit u){assert(u);return 0;}
static OSStatus AudioUnitUninitialize(AudioUnit u){assert(u);return 0;}
static OSStatus AudioUnitSetProperty(AudioUnit u,unsigned p,unsigned s,unsigned b,const void*v,unsigned n){assert(u);(void)p;(void)s;(void)b;(void)v;(void)n;return 0;}
#include "af6_remoteio.h"

static int result, done;
static short input[50000*2];
static void *write_large(void *unused){(void)unused;result=play(input,50000,play_samples_are_timed,0,0);__atomic_store_n(&done,1,__ATOMIC_RELEASE);return NULL;}
static void *write_one(void *unused){(void)unused;result=play(input,1,play_samples_are_timed,0,0);__atomic_store_n(&done,1,__ATOMIC_RELEASE);return NULL;}
int main(void){
 assert(init(0,NULL)==0);assert(registered_loop && registered_loop!=CFRunLoopGetMain());
 assert(configure(44100,NULL)==0);
 short out[4096*2];AudioBufferList data={1,{{2,sizeof(out),out}}};
 AudioTimeStamp stamp={mach_absolute_time(),kAudioTimeStampHostTimeValid};
 pthread_mutex_lock(&buffer_lock);memset(out,127,sizeof(out));
 assert(render_callback(NULL,NULL,&stamp,0,4096,&data)==0);
 pthread_mutex_unlock(&buffer_lock);
 for(unsigned i=0;i<4096*2;i++)assert(out[i]==0);
 assert(lock_misses==1);
 for(unsigned i=0;i<50000*2;i++)input[i]=(short)(i%30000+1);
 pthread_t writer;assert(pthread_create(&writer,NULL,write_large,NULL)==0);
 while(!__atomic_load_n(&starts,__ATOMIC_ACQUIRE))usleep(1000);
 unsigned position=0;
 while(position<50000){
  pthread_mutex_lock(&buffer_lock);unsigned available=pcm.occupancy/4;pthread_mutex_unlock(&buffer_lock);
  if(!available){usleep(1000);continue;}
  unsigned take=available<4096?available:4096;
  stamp.mHostTime=mach_absolute_time();assert(render_callback(NULL,NULL,&stamp,0,take,&data)==0);
  assert(memcmp(out,input+position*2,take*4)==0);position+=take;
 }
 pthread_join(writer,NULL);assert(result==0 && rendered_timed_frames==50000);
 interruption_listener(NULL,kAudioSessionBeginInterruption);
 assert(!running && interrupted && play(input,10,0,0,0)==-EINTR);
 interruption_listener(NULL,kAudioSessionEndInterruption);assert(running && !interrupted);
 /* Flush must invalidate the tail of an already blocked producer. */
 pthread_mutex_lock(&buffer_lock);pcm.occupancy=pcm.capacity;tags.occupancy=tags.capacity;pthread_mutex_unlock(&buffer_lock);
 done=0;assert(pthread_create(&writer,NULL,write_one,NULL)==0);usleep(20000);flush();pthread_join(writer,NULL);
 assert(result==-ECANCELED && pcm.occupancy==0 && resets>0);
 assert(configure(48000,NULL)==0 && rate==48000);assert(play(input,10,0,0,0)==0);
 long queued;assert(delay(&queued)==-EAGAIN); /* no timestamp for the restarted unit */
 stamp.mHostTime=mach_absolute_time();assert(render_callback(NULL,NULL,&stamp,0,10,&data)==0);
 assert(delay(&queued)==0 && queued>=0);
 data.mNumberBuffers=0;assert(render_callback(NULL,NULL,&stamp,0,10,&data)==kAudio_ParamError);
 /* Reusing a silence hint must never suppress subsequent nonzero PCM. */
 AudioUnitRenderActionFlags flags=kAudioUnitRenderAction_OutputIsSilence;
 data.mNumberBuffers=1;
 stop();assert(!output_unit && !initialized);
 assert(configure(44100,NULL)==0 && rate==44100 && unit_instances==3);
 assert(play(input,10,0,0,0)==0);
 stamp.mHostTime=mach_absolute_time();
 assert(render_callback(NULL,&flags,&stamp,0,10,&data)==0);
 assert(!(flags & kAudioUnitRenderAction_OutputIsSilence));
 assert(memcmp(out,input,40)==0 && render_probe_peak>0 && nonzero_render_callbacks>0);
 assert(render_callback(NULL,&flags,&stamp,0,10,&data)==0);
 assert(flags & kAudioUnitRenderAction_OutputIsSilence);
 stop();assert(created==disposed);
 assert(configure(44100,NULL)==0 && unit_instances==4);
 assert(play(input,10,0,0,0)==0);
 flags=kAudioUnitRenderAction_OutputIsSilence;
 assert(render_callback(NULL,&flags,&stamp,0,10,&data)==0 && !(flags & kAudioUnitRenderAction_OutputIsSilence));
 assert(memcmp(out,input,40)==0);
 stop();assert(created==disposed);
 deinit();assert(!output_unit && !pcm_storage && !encoded_format);
 puts("PASS: actual RemoteIO backend: nonblocking render, large write, interruption, FLUSH cancellation, 44.1/48/44.1 and same-rate session recreation, silence hints, stale delay, teardown");
}

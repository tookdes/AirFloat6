/* Target-side dependency exercise, no network listeners. SPDX-License-Identifier: MIT */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <libconfig.h>
#include <plist/plist.h>
#include <popt.h>
#include <sodium.h>
#include <gcrypt.h>
#include <mbedtls/entropy.h>
#include <mbedtls/sha256.h>
#include <mbedtls/version.h>
#include <libavcodec/avcodec.h>
#include <libavformat/avformat.h>
#include <libavutil/channel_layout.h>
#include <libswresample/swresample.h>
#include "af6_clock.h"

#define CHECK(expr) do { if (!(expr)) { fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #expr); return 1; } } while (0)

/* Diagnostic access to the pinned libgcrypt implementation: verify the TLS port,
 * which ordinary single-thread version checks would not exercise. */
extern void _gcry_thread_context_set_fsi(unsigned long value);
extern unsigned long _gcry_thread_context_get_fsi(void);
static void *tls_worker(void *unused) {
  (void)unused;
  if (_gcry_thread_context_get_fsi() != 0) return (void *)1;
  _gcry_thread_context_set_fsi(0xdef);
  return _gcry_thread_context_get_fsi() == 0xdef ? NULL : (void *)1;
}

int main(void) {
  CHECK(getuid() != 0); /* Exercise the same entropy and filesystem rights as the receiver. */
  uint64_t before = af6_mach_now_ns();
  usleep(1000);
  CHECK(af6_mach_now_ns() > before);
  unsigned char entropy[32], digest[32];
  const unsigned char abc_sha256[32] = {
    0xba,0x78,0x16,0xbf,0x8f,0x01,0xcf,0xea,0x41,0x41,0x40,0xde,0x5d,0xae,0x22,0x23,
    0xb0,0x03,0x61,0xa3,0x96,0x17,0x7a,0x9c,0xb4,0x10,0xff,0x61,0xf2,0x00,0x15,0xad};
  mbedtls_entropy_context ctx;
  mbedtls_entropy_init(&ctx);
  CHECK(mbedtls_entropy_func(&ctx, entropy, sizeof(entropy)) == 0);
  mbedtls_entropy_free(&ctx);
  CHECK(mbedtls_sha256((const unsigned char *)"abc", 3, digest, 0) == 0);
  CHECK(memcmp(digest, abc_sha256, 32) == 0);
  CHECK(sodium_init() >= 0);
  unsigned char pk[crypto_sign_PUBLICKEYBYTES], sk[crypto_sign_SECRETKEYBYTES];
  unsigned char sig[crypto_sign_BYTES];
  CHECK(crypto_sign_keypair(pk, sk) == 0);
  CHECK(crypto_sign_detached(sig, NULL, entropy, sizeof(entropy), sk) == 0);
  CHECK(crypto_sign_verify_detached(sig, entropy, sizeof(entropy), pk) == 0);
  sig[0] ^= 1;
  CHECK(crypto_sign_verify_detached(sig, entropy, sizeof(entropy), pk) != 0);
  sodium_memzero(sk, sizeof(sk));
  CHECK(gcry_check_version(GCRYPT_VERSION) != NULL);
  CHECK(gcry_control(GCRYCTL_DISABLE_SECMEM, 0) == 0);
  CHECK(gcry_control(GCRYCTL_INITIALIZATION_FINISHED, 0) == 0);
  _gcry_thread_context_set_fsi(0xabc);
  for (unsigned i = 0; i < 16; i++) {
    pthread_t thread; void *result;
    CHECK(pthread_create(&thread, NULL, tls_worker, NULL) == 0);
    CHECK(pthread_join(thread, &result) == 0 && result == NULL);
    CHECK(_gcry_thread_context_get_fsi() == 0xabc);
  }
  _gcry_thread_context_set_fsi(0);
  gcry_randomize(entropy, sizeof(entropy), GCRY_STRONG_RANDOM);
  gcry_md_hash_buffer(GCRY_MD_SHA256, digest, "abc", 3);
  CHECK(memcmp(digest, abc_sha256, 32) == 0);
  config_t config;
  config_init(&config);
  CHECK(config_read_string(&config, "general = { name = \"AP2Port\"; };") == CONFIG_TRUE);
  const char *name = NULL;
  CHECK(config_lookup_string(&config, "general.name", &name) && strcmp(name, "AP2Port") == 0);
  config_destroy(&config);
  plist_t dict = plist_new_dict(), decoded = NULL;
  plist_dict_set_item(dict, "stage", plist_new_string("B"));
  char *binary = NULL; uint32_t length = 0;
  CHECK(plist_to_bin(dict, &binary, &length) == PLIST_ERR_SUCCESS);
  CHECK(plist_from_bin(binary, length, &decoded) == PLIST_ERR_SUCCESS);
  CHECK(plist_dict_get_size(decoded) == 1);
  plist_free(dict); plist_free(decoded); plist_mem_free(binary);
  const char *argv[] = {"smoke", NULL};
  poptContext args = poptGetContext("smoke", 1, argv, NULL, 0);
  CHECK(args != NULL && poptGetNextOpt(args) == -1); poptFreeContext(args);
  const enum AVCodecID ids[] = {AV_CODEC_ID_AAC, AV_CODEC_ID_ALAC, AV_CODEC_ID_PCM_S16BE};
  for (unsigned i = 0; i < sizeof(ids)/sizeof(*ids); i++) CHECK(avcodec_find_decoder(ids[i]) != NULL);
  AVFormatContext *format = avformat_alloc_context(); CHECK(format != NULL); avformat_free_context(format);
  AVChannelLayout stereo = AV_CHANNEL_LAYOUT_STEREO;
  SwrContext *resampler = NULL;
  CHECK(swr_alloc_set_opts2(&resampler, &stereo, AV_SAMPLE_FMT_S16, 48000,
                           &stereo, AV_SAMPLE_FMT_S16, 44100, 0, NULL) == 0);
  CHECK(swr_init(resampler) == 0);
  short in[2 * 441] = {0}, out[2 * 600];
  const unsigned char *inputs[] = {(const unsigned char *)in};
  unsigned char *outputs[] = {(unsigned char *)out};
  CHECK(swr_convert(resampler, outputs, 600, inputs, 441) > 0); swr_free(&resampler);
  printf("PASS: uid=%u mbedTLS=%s sodium=%s gcrypt=%s FFmpeg=%s clock=mach_absolute_time\n",
         (unsigned)getuid(), MBEDTLS_VERSION_STRING, sodium_version_string(), gcry_check_version(NULL), av_version_info());
  return 0;
}

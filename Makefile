GO_EASY_ON_ME = 1
TARGET := iphone:clang:10.3:6.0
ARCHS := armv7
INSTALL_TARGET_PROCESSES = AirFloat

include $(THEOS)/makefiles/common.mk

APPLICATION_NAME = AirFloat

LIBAIRFLOAT_C = $(filter-out libairfloat/libairfloat/crypt_cc.c libairfloat/libairfloat/decoder_alac_apple.c, $(wildcard libairfloat/libairfloat/*.c))

AirFloat_FILES = \
    $(wildcard AirFloat/*.m) \
    $(LIBAIRFLOAT_C) \
    libairfloat/libairfloat/audiooutput_apple.m \
    libairfloat/libairfloat/DeviceIDRetriver.m

AirFloat_OBJ_FILES = libairfloat/libcrypto.a

AirFloat_FRAMEWORKS = UIKit Foundation CoreGraphics QuartzCore AudioToolbox SystemConfiguration CFNetwork CoreAudio MediaPlayer AVFoundation Security
AirFloat_WEAK_FRAMEWORKS = CoreImage OpenGLES

AirFloat_CFLAGS = -std=gnu99 -fblocks -Wno-deprecated-declarations -Ilibairfloat -Ilibairfloat/libairfloat -include stddef.h -include stdlib.h -include stdint.h -include string.h -include limits.h -include stdbool.h
AirFloat_LDFLAGS = -Wl,-U,_objc_msgSend_stret -lgcc_s.1

AirFloat_USE_MODULES = 0
AirFloat_INSTALL_PATH = /Applications

include $(THEOS_MAKE_PATH)/application.mk

GO_EASY_ON_ME = 1
TARGET := iphone:clang:10.3:6.0
ARCHS := armv7
THEOS ?= /Volumes/Optane/theos
include $(THEOS)/makefiles/common.mk
TOOL_NAME = airfloat-ap2-probe
airfloat-ap2-probe_FILES = main.m probe_core.c
airfloat-ap2-probe_FRAMEWORKS = Foundation AVFoundation AudioToolbox
airfloat-ap2-probe_USE_MODULES = 0
airfloat-ap2-probe_CFLAGS = -std=gnu99 -DTHEOS_LEAN_AND_MEAN=1 -fno-objc-arc -fno-modules -Wall -Wextra -Werror=unguarded-availability -Wno-deprecated-declarations -Wno-deprecated-module-dot-map
airfloat-ap2-probe_LDFLAGS = -Wl,-U,_objc_msgSend_stret -lgcc_s.1
airfloat-ap2-probe_INSTALL_PATH = /usr/local/libexec
include $(THEOS_MAKE_PATH)/tool.mk

##################################################################
# Board PID # Board Name       # PRODUCT # Note
##################################################################
# YK-L1   # YOUKU YK-L1     # MT7620  #
##################################################################

CFLAGS += -DBOARD_YKL1 -DVENDOR_YOUKU
BOARD_NUM_USB_PORTS=1

# Keep the normal YK-L1 image unchanged; private defaults never enter Git.
ifeq ($(CONFIG_FIRMWARE_YKL1_BRIDGE),y)
CFLAGS += -DUSE_YKL1_BRIDGE
ifeq ($(CONFIG_FIRMWARE_YKL1_RECOVERY),y)
ifneq ($(CONFIG_FIRMWARE_WIFI2_DRIVER),2.7)
$(error YK-L1 recovery requires the MT7620 2.7 driver)
endif
ifeq ($(CONFIG_FIRMWARE_YKL1_AUTOCONNECT_EXPERIMENTAL),y)
$(error YK-L1 recovery and legacy auto-connect cannot run together)
endif
CFLAGS += -DUSE_YKL1_RECOVERY
endif
ifeq ($(CONFIG_FIRMWARE_YKL1_AUTOCONNECT_EXPERIMENTAL),y)
CFLAGS += -DUSE_YKL1_AUTOCONNECT_EXPERIMENTAL
endif
ifneq ($(wildcard $(ROOTDIR)/configs/boards/YOUKU/YK-L1/bridge-private.h),)
CFLAGS += -include $(ROOTDIR)/configs/boards/YOUKU/YK-L1/bridge-private.h
endif
endif

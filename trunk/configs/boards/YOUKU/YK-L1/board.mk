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
ifneq ($(wildcard $(ROOTDIR)/configs/boards/YOUKU/YK-L1/bridge-private.h),)
CFLAGS += -include $(ROOTDIR)/configs/boards/YOUKU/YK-L1/bridge-private.h
endif
endif

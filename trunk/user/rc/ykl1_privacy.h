#ifndef YKL1_PRIVACY_H
#define YKL1_PRIVACY_H
/* Feature defaults on only in the private bridge build. No EEPROM mutation. */
static inline int ykl1_privacy_enabled(void)
{
#if defined(USE_YKL1_BRIDGE)
 return get_ap_mode() && nvram_get_int("rt_mode_x")==3 &&
        !nvram_match("ykl1_privacy", "0");
#else
 return 0;
#endif
}
#endif

#ifndef YKL1_RECOVER_POLICY_H
#define YKL1_RECOVER_POLICY_H
struct yk_policy {
 unsigned down, misses, failures;
 unsigned long next;
};
static __inline int yk_due(struct yk_policy *p, unsigned long now, int enabled, int linked)
{
 if (!enabled || linked) {
  p->down = p->misses = p->failures = 0;
  p->next = now + (linked ? 15 : 30);
  return 0;
 }
 if (p->down < 3) p->down++;
 return p->down >= 3 && now >= p->next;
}
static __inline void yk_failed(struct yk_policy *p, unsigned long now)
{
 unsigned delay;
 if (p->failures < 5) p->failures++;
 delay = 10U << (p->failures - 1);
 if (delay > 120) delay = 120;
 p->next = now + delay;
}
#endif

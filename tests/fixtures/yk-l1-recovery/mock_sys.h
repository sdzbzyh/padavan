int mock_open(const char *, int, ...);
int mock_close(int);
int mock_flock(int, int);
int mock_daemon(int, int);
int mock_socket(int, int, int);
int mock_prctl(int, ...);
void mock_signal(int, void (*)(int));
int mock_sysinfo(struct sysinfo *);
unsigned mock_sleep(unsigned);
int mock_ioctl(int, unsigned long, void *);
FILE *mock_fopen(const char *, const char *);
#define open mock_open
#define close mock_close
#define flock mock_flock
#define daemon mock_daemon
#define socket mock_socket
#define prctl mock_prctl
#define signal mock_signal
#define sysinfo(info) mock_sysinfo(info)
#define sleep mock_sleep
#define ioctl mock_ioctl
#define fopen mock_fopen

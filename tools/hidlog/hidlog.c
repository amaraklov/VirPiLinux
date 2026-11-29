// hidlog: LD_PRELOAD shim that logs HID feature reports sent/received on
// /dev/hidraw* (HIDIOCSFEATURE / HIDIOCGFEATURE).  Every call is passed to the
// real ioctl() unchanged; this only records the buffers.
//
// Build:  gcc -O2 -shared -fPIC -o hidlog.so hidlog.c -ldl
// Use:    VPC_HIDLOG=/path/log.txt LD_PRELOAD=/path/hidlog.so <program> ...
//
// Log line:  <unix time> <pid> <S|G> <hidraw path> <len> <hex bytes>
//   S = set feature (host -> device), G = get feature (device -> host, logged
//   after the call returns, with the bytes the device answered).
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <linux/hidraw.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/time.h>
#include <unistd.h>

static int (*real_ioctl)(int, unsigned long, ...);
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static FILE *logf;

static void init(void) {
    if (!real_ioctl) real_ioctl = dlsym(RTLD_NEXT, "ioctl");
    if (!logf) {
        const char *p = getenv("VPC_HIDLOG");
        if (p) logf = fopen(p, "a");
    }
}

static void log_buf(char dir, int fd, const unsigned char *buf, int len) {
    char link[64], path[256];
    snprintf(link, sizeof link, "/proc/self/fd/%d", fd);
    ssize_t n = readlink(link, path, sizeof path - 1);
    if (n < 0) return;
    path[n] = 0;
    if (strncmp(path, "/dev/hidraw", 11) != 0) return;
    struct timeval tv;
    gettimeofday(&tv, NULL);
    pthread_mutex_lock(&lock);
    if (logf) {
        fprintf(logf, "%ld.%06ld %d %c %s %d ", (long)tv.tv_sec, (long)tv.tv_usec,
                getpid(), dir, path, len);
        for (int i = 0; i < len; i++) fprintf(logf, "%02x", buf[i]);
        fputc('\n', logf);
        fflush(logf);
    }
    pthread_mutex_unlock(&lock);
}

int ioctl(int fd, unsigned long req, ...) {
    va_list ap;
    va_start(ap, req);
    void *arg = va_arg(ap, void *);
    va_end(ap);
    init();

    unsigned type = _IOC_TYPE(req), nr = _IOC_NR(req), size = _IOC_SIZE(req);
    int is_hid = (type == 'H');
    if (is_hid && nr == 0x06 && arg)            // HIDIOCSFEATURE
        log_buf('S', fd, arg, (int)size);

    int ret = real_ioctl(fd, req, arg);

    if (is_hid && nr == 0x07 && arg && ret > 0) // HIDIOCGFEATURE
        log_buf('G', fd, arg, ret);
    return ret;
}

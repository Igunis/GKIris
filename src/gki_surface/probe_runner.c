/* A bounded Android/Linux probe. Its two JSON lines are a transport protocol,
 * not an access-control verdict. Build with an Android NDK clang for a device.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/syscall.h>
#include <sys/types.h>
#include <time.h>
#include <unistd.h>

#define PROTOCOL "gki-probe/1"

static void json_string(const char *value) {
    const unsigned char *p = (const unsigned char *)value;
    putchar('"');
    for (; *p; ++p) {
        if (*p == '"' || *p == '\\') {
            putchar('\\');
            putchar(*p);
        } else if (*p < 0x20) {
            printf("\\u%04x", *p);
        } else {
            putchar(*p);
        }
    }
    putchar('"');
}

static void json_nullable(const char *value) {
    if (value[0]) json_string(value);
    else fputs("null", stdout);
}

static void trim(char *value) {
    size_t n = strlen(value);
    while (n && (value[n - 1] == '\n' || value[n - 1] == '\r')) value[--n] = '\0';
}

static void read_context(char uid[128], char gid[128], char cap_eff[64],
                         char seccomp[32], char seccomp_filters[32],
                         char no_new_privs[32], char label[256]) {
    FILE *stream = fopen("/proc/self/status", "r");
    char line[512];
    if (stream) {
        while (fgets(line, sizeof line, stream)) {
            const struct { const char *key; char *destination; size_t size; } fields[] = {
                {"Uid:\t", uid, 128}, {"Gid:\t", gid, 128},
                {"CapEff:\t", cap_eff, 64}, {"Seccomp:\t", seccomp, 32},
                {"Seccomp_filters:\t", seccomp_filters, 32},
                {"NoNewPrivs:\t", no_new_privs, 32}
            };
            for (size_t i = 0; i < sizeof fields / sizeof fields[0]; ++i) {
                size_t key_size = strlen(fields[i].key);
                if (strncmp(line, fields[i].key, key_size) == 0) {
                    snprintf(fields[i].destination, fields[i].size, "%s", line + key_size);
                    trim(fields[i].destination);
                }
            }
        }
        fclose(stream);
    }
    stream = fopen("/proc/self/attr/current", "r");
    if (stream) {
        if (fgets(label, 256, stream)) trim(label);
        fclose(stream);
    }
}

static void json_id_array(const char *value) {
    unsigned int ids[4];
    char extra;
    if (sscanf(value, "%u %u %u %u %c", &ids[0], &ids[1], &ids[2], &ids[3], &extra) != 4) {
        fputs("null", stdout);
        return;
    }
    printf("[%u,%u,%u,%u]", ids[0], ids[1], ids[2], ids[3]);
}

static void json_groups(void) {
    int count = getgroups(0, NULL);
    if (count < 0 || count > 65536) {
        fputs("null", stdout);
        return;
    }
    gid_t *groups = calloc((size_t)(count ? count : 1), sizeof *groups);
    if (!groups || getgroups(count, groups) != count) {
        fputs("null", stdout);
        free(groups);
        return;
    }
    putchar('[');
    for (int i = 0; i < count; ++i) printf("%s%u", i ? "," : "", (unsigned int)groups[i]);
    putchar(']');
    free(groups);
}

static void json_namespaces(void) {
    const char *names[] = {"mnt", "pid", "user", "net", "ipc", "uts", "cgroup", "time"};
    char path[80], target[128];
    putchar('{');
    for (size_t i = 0; i < sizeof names / sizeof names[0]; ++i) {
        snprintf(path, sizeof path, "/proc/self/ns/%s", names[i]);
        ssize_t length = readlink(path, target, sizeof target - 1);
        if (length >= 0) target[length] = '\0';
        printf("%s", i ? "," : "");
        json_string(names[i]);
        putchar(':');
        json_nullable(length >= 0 ? target : "");
    }
    putchar('}');
}

static void print_context(const char *request_id) {
    char uid[128] = "", gid[128] = "", cap_eff[64] = "";
    char seccomp[32] = "", seccomp_filters[32] = "";
    char no_new_privs[32] = "", label[256] = "";
    read_context(uid, gid, cap_eff, seccomp, seccomp_filters, no_new_privs, label);
    fputs("{\"protocol\":\"" PROTOCOL "\",\"type\":\"context\",\"request_id\":", stdout);
    json_string(request_id);
    printf(",\"pid\":%ld,\"uid\":", (long)getpid());
    json_id_array(uid);
    fputs(",\"gid\":", stdout);
    json_id_array(gid);
    fputs(",\"groups\":", stdout);
    json_groups();
    fputs(",\"cap_eff\":", stdout);
    json_nullable(cap_eff);
    fputs(",\"seccomp\":", stdout);
    json_nullable(seccomp);
    fputs(",\"seccomp_filters\":", stdout);
    json_nullable(seccomp_filters);
    fputs(",\"no_new_privs\":", stdout);
    json_nullable(no_new_privs);
    fputs(",\"selinux_context\":", stdout);
    json_nullable(label);
    fputs(",\"namespaces\":", stdout);
    json_namespaces();
    fputs("}\n", stdout);
    fflush(stdout);
}

static int valid_id(const char *id) {
    size_t n = strlen(id);
    if (!n || n > 80) return 0;
    for (size_t i = 0; i < n; ++i) {
        char c = id[i];
        if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
              (c >= '0' && c <= '9') || c == '_' || c == '-' || c == '.')) return 0;
    }
    return 1;
}

static int valid_device_path(const char *path) {
    if (strncmp(path, "/dev/", 5) != 0 || !path[5]) return 0;
    const char *component = path + 5;
    for (const char *p = component; ; ++p) {
        if (*p == '/' || *p == '\0') {
            size_t n = (size_t)(p - component);
            if (!n || (n == 1 && component[0] == '.') ||
                (n == 2 && component[0] == '.' && component[1] == '.')) return 0;
            if (!*p) break;
            component = p + 1;
        }
    }
    return 1;
}

static long open_device_without_symlinks(const char *path, int flags) {
    char *copy = strdup(path + 1);
    if (!copy) return -1;
    int directory = open("/", O_PATH | O_DIRECTORY | O_CLOEXEC);
    if (directory < 0) {
        free(copy);
        return -1;
    }
    char *save = NULL;
    char *part = strtok_r(copy, "/", &save);
    while (part) {
        char *next_part = strtok_r(NULL, "/", &save);
        if (!next_part) {
            long result = syscall(SYS_openat, directory, part, flags, 0);
            int saved_errno = errno;
            close(directory);
            free(copy);
            errno = saved_errno;
            return result;
        }
        int next = openat(directory, part, O_PATH | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
        int saved_errno = errno;
        close(directory);
        if (next < 0) {
            free(copy);
            errno = saved_errno;
            return -1;
        }
        directory = next;
        part = next_part;
    }
    close(directory);
    free(copy);
    errno = EINVAL;
    return -1;
}

static void on_alarm(int signal_number) {
    (void)signal_number;
    _exit(124);
}

int main(int argc, char **argv) {
    if (argc != 7 || !valid_id(argv[1])) return 64;
    const int is_open = strcmp(argv[2], "openat") == 0;
    const int is_pid = strcmp(argv[2], "getpid") == 0;
    if (!is_open && !is_pid) return 64;
    if (is_open && !valid_device_path(argv[3])) return 64;
    if (is_pid && (strcmp(argv[3], "-") || strcmp(argv[4], "-"))) return 64;
    int flags = O_CLOEXEC | O_NOCTTY | O_NOFOLLOW;
    if (is_open) {
        if (strcmp(argv[4], "read") == 0) flags |= O_RDONLY;
        else if (strcmp(argv[4], "write") == 0) flags |= O_WRONLY;
        else if (strcmp(argv[4], "read_write") == 0) flags |= O_RDWR;
        else return 64;
    }
    if (strcmp(argv[5], "1") == 0) flags |= O_NONBLOCK;
    else if (strcmp(argv[5], "0") != 0) return 64;
    char *end = NULL;
    errno = 0;
    long timeout = strtol(argv[6], &end, 10);
    if (errno || !end || *end || timeout < 1 || timeout > 60) return 64;
    struct sigaction alarm_action = {0};
    alarm_action.sa_handler = on_alarm;
    sigemptyset(&alarm_action.sa_mask);
    if (sigaction(SIGALRM, &alarm_action, NULL) != 0) return 70;

    alarm((unsigned int)timeout);
    print_context(argv[1]);
    struct timespec before, after;
    if (clock_gettime(CLOCK_MONOTONIC, &before) != 0) return 70;
    errno = 0;
    long value = is_open ? open_device_without_symlinks(argv[3], flags)
                         : syscall(SYS_getpid);
    int operation_errno = value == -1 ? errno : 0;
    int cleanup_errno = 0;
    if (is_open && value >= 0 && close((int)value) != 0) cleanup_errno = errno;
    if (clock_gettime(CLOCK_MONOTONIC, &after) != 0) return 70;
    long long elapsed_ns = (long long)(after.tv_sec - before.tv_sec) * 1000000000LL +
                           (long long)(after.tv_nsec - before.tv_nsec);
    fputs("{\"protocol\":\"" PROTOCOL "\",\"type\":\"result\",\"request_id\":", stdout);
    json_string(argv[1]);
    fputs(",\"operation\":", stdout);
    json_string(argv[2]);
    printf(",\"raw_return\":%ld,\"errno\":%d,\"elapsed_ns\":%lld,\"cleanup_errno\":%d}\n",
           value, operation_errno, elapsed_ns, cleanup_errno);
    int flushed = fflush(stdout);
    alarm(0);
    return flushed == 0 ? 0 : 74;
}

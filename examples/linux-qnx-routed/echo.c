/* Portable TCP/UDP echo diagnostic for Linux and QNX. No application protocol. */
#define _POSIX_C_SOURCE 200112L
#include <sys/types.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <arpa/inet.h>
#include <netinet/in.h>
#include <poll.h>
#include <signal.h>
#include <unistd.h>
#include <fcntl.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static volatile sig_atomic_t stopping;
static void stop_server(int number) { (void)number; stopping = 1; }

static int address(struct sockaddr_in *out, const char *ip, const char *port) {
    char *end;
    long value = strtol(port, &end, 10);
    memset(out, 0, sizeof(*out));
    if (!*port || *end || value < 1 || value > 65535 || inet_pton(AF_INET, ip, &out->sin_addr) != 1)
        return -1;
    out->sin_family = AF_INET;
    out->sin_port = htons((unsigned short)value);
    return 0;
}

static int open_socket(int type) {
    struct timeval timeout = {3, 0};
    int fd = socket(AF_INET, type, 0);
    if (fd < 0) return -1;
    if (setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout)) < 0 ||
        setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof(timeout)) < 0) {
        close(fd); return -1;
    }
    return fd;
}

static int send_all(int fd, const char *data, size_t length) {
    size_t done = 0;
    while (done < length && !stopping) {
        ssize_t count = send(fd, data + done, length - done, 0);
        if (count < 0 && errno == EINTR) continue;
        if (count <= 0) return -1;
        done += (size_t)count;
    }
    return done == length ? 0 : -1;
}

static int serve(const struct sockaddr_in *endpoint) {
    enum {CLIENTS = 16};
    struct pollfd fds[CLIENTS + 2];
    char data[65536];
    int i, result = 0;
    for (i = 0; i < CLIENTS + 2; ++i) { fds[i].fd = -1; fds[i].events = POLLIN; }
    fds[0].fd = open_socket(SOCK_STREAM);
    fds[1].fd = open_socket(SOCK_DGRAM);
    if (fds[0].fd < 0 || fds[1].fd < 0) { result = 1; goto cleanup; }
    for (i = 0; i < 2; ++i) {
        int yes = 1;
        if (setsockopt(fds[i].fd, SOL_SOCKET, SO_REUSEADDR, &yes, sizeof(yes)) < 0 ||
            bind(fds[i].fd, (const struct sockaddr *)endpoint, sizeof(*endpoint)) < 0) {
            result = 1; goto cleanup;
        }
    }
    if (listen(fds[0].fd, CLIENTS) < 0) { result = 1; goto cleanup; }
    puts("ECHO_READY tcp+udp"); fflush(stdout);
    while (!stopping) {
        int ready = poll(fds, CLIENTS + 2, 200);
        if (ready < 0) { if (errno == EINTR) continue; result = 1; break; }
        if (fds[0].revents & POLLIN) {
            int client = accept(fds[0].fd, NULL, NULL);
            if (client >= 0) {
                struct timeval timeout = {3, 0};
                if (setsockopt(client, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof(timeout)) < 0) {
                    close(client); continue;
                }
                for (i = 2; i < CLIENTS + 2 && fds[i].fd >= 0; ++i) {}
                if (i < CLIENTS + 2) { fds[i].fd = client; fds[i].revents = 0; }
                else close(client);
            }
        }
        if (fds[1].revents & POLLIN) {
            struct sockaddr_in peer;
            socklen_t size = sizeof(peer);
            ssize_t count = recvfrom(fds[1].fd, data, sizeof(data), 0, (struct sockaddr *)&peer, &size);
            if (count >= 0 && sendto(fds[1].fd, data, (size_t)count, 0, (struct sockaddr *)&peer, size) != count) {
                result = 1; break;
            }
        }
        for (i = 2; i < CLIENTS + 2; ++i) {
            if (fds[i].fd < 0) continue;
            if (fds[i].revents & (POLLIN | POLLHUP | POLLERR | POLLNVAL)) {
                ssize_t count = recv(fds[i].fd, data, sizeof(data), 0);
                if (count <= 0 || send_all(fds[i].fd, data, (size_t)count) < 0) {
                    close(fds[i].fd); fds[i].fd = -1;
                }
            }
        }
    }
cleanup:
    if (result) perror("echo server");
    for (i = 0; i < CLIENTS + 2; ++i) if (fds[i].fd >= 0) close(fds[i].fd);
    if (!result) puts("ECHO_STOPPED");
    return result;
}

static int connect_tcp(int fd, const struct sockaddr_in *endpoint) {
    int flags = fcntl(fd, F_GETFL, 0), error = 0;
    socklen_t size = sizeof(error);
    struct pollfd pending = {fd, POLLOUT, 0};
    if (flags < 0 || fcntl(fd, F_SETFL, flags | O_NONBLOCK) < 0) return -1;
    if (connect(fd, (const struct sockaddr *)endpoint, sizeof(*endpoint)) < 0) {
        if (errno != EINPROGRESS || poll(&pending, 1, 3000) <= 0) return -1;
        if (getsockopt(fd, SOL_SOCKET, SO_ERROR, &error, &size) < 0) return -1;
        if (error) { errno = error; return -1; }
    }
    return fcntl(fd, F_SETFL, flags);
}

static int check(const struct sockaddr_in *endpoint, const char *message) {
    char data[65536];
    size_t length = strlen(message), done = 0;
    int fd = -1, result = 1;
    ssize_t count;
    if (length > 65507) { fputs("message too large\n", stderr); return 2; }
    fd = open_socket(SOCK_STREAM);
    if (fd < 0 || connect_tcp(fd, endpoint) < 0 || send_all(fd, message, length) < 0) goto cleanup;
    while (done < length) {
        count = recv(fd, data + done, length - done, 0);
        if (count < 0 && errno == EINTR) continue;
        if (count <= 0) goto cleanup;
        done += (size_t)count;
    }
    if (memcmp(data, message, length)) { fputs("TCP payload mismatch\n", stderr); goto cleanup; }
    close(fd);
    fd = open_socket(SOCK_DGRAM);
    if (fd < 0 || connect(fd, (const struct sockaddr *)endpoint, sizeof(*endpoint)) < 0) goto cleanup;
    if (send(fd, message, length, 0) != (ssize_t)length) goto cleanup;
    count = recv(fd, data, sizeof(data), 0);
    if (count != (ssize_t)length || memcmp(data, message, length)) {
        fputs("UDP payload mismatch or timeout\n", stderr); goto cleanup;
    }
    puts("ECHO_OK tcp+udp payload matched");
    result = 0;
cleanup:
    if (result) fputs("ECHO_FAILED tcp/udp connection, timeout or payload mismatch\n", stderr);
    if (fd >= 0) close(fd);
    return result;
}

int main(int argc, char **argv) {
    struct sockaddr_in endpoint;
    struct sigaction action;
    if ((argc != 4 && argc != 5) || (strcmp(argv[1], "server") && strcmp(argv[1], "check")) ||
        (!strcmp(argv[1], "server") && argc != 4) || address(&endpoint, argv[2], argv[3]) < 0) {
        fprintf(stderr, "usage: %s server|check IPv4 PORT [message]\n", argv[0]); return 2;
    }
    memset(&action, 0, sizeof(action));
    action.sa_handler = stop_server;
    sigemptyset(&action.sa_mask);
    sigaction(SIGINT, &action, NULL);
    sigaction(SIGTERM, &action, NULL);
    signal(SIGPIPE, SIG_IGN);
    return !strcmp(argv[1], "server") ? serve(&endpoint) : check(&endpoint, argc == 5 ? argv[4] : "bjVNet echo");
}

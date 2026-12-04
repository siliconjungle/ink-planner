#define _POSIX_C_SOURCE 200809L
/* Benchmark accounting only. The real compiler retains all proof authority. */
#include <errno.h>
#include <signal.h>
#include <sqlite3.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static double now(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) return -1;
    return (double)t.tv_sec + (double)t.tv_nsec / 1e9;
}

static int charge(const char *command) {
    sqlite3 *db = NULL;
    sqlite3_stmt *statement = NULL;
    const char *path = getenv("INK_BENCH_COUNTER");
    int ok = 0;
    if (!path || sqlite3_open(path, &db) != SQLITE_OK) goto done;
    sqlite3_busy_timeout(db, 10000);
    if (sqlite3_exec(db, "BEGIN IMMEDIATE", NULL, NULL, NULL) != SQLITE_OK) goto done;
    if (sqlite3_prepare_v2(db, "SELECT quota,used,deadline FROM budget", -1, &statement, NULL) != SQLITE_OK) goto done;
    if (sqlite3_step(statement) != SQLITE_ROW) goto done;
    if (sqlite3_column_int64(statement, 1) >= sqlite3_column_int64(statement, 0) ||
        now() < 0 || now() >= sqlite3_column_double(statement, 2)) goto done;
    sqlite3_finalize(statement); statement = NULL;
    if (sqlite3_exec(db, "UPDATE budget SET used=used+1", NULL, NULL, NULL) != SQLITE_OK) goto done;
    if (sqlite3_prepare_v2(db, "INSERT INTO requests(command,created) VALUES(?,?)", -1, &statement, NULL) != SQLITE_OK) goto done;
    sqlite3_bind_text(statement, 1, command, -1, SQLITE_TRANSIENT);
    sqlite3_bind_double(statement, 2, now());
    if (sqlite3_step(statement) != SQLITE_DONE) goto done;
    sqlite3_finalize(statement); statement = NULL;
    if (sqlite3_exec(db, "COMMIT", NULL, NULL, NULL) == SQLITE_OK) ok = 1;
done:
    if (statement) sqlite3_finalize(statement);
    if (db) { if (!ok) sqlite3_exec(db, "ROLLBACK", NULL, NULL, NULL); sqlite3_close(db); }
    if (!ok) fputs("shared benchmark compiler budget exhausted or unavailable\n", stderr);
    return ok;
}

int main(int argc, char **argv) {
    const char *real = getenv("INK_BENCH_COMPILER");
    const char *command = argc > 1 ? argv[1] : "help";
    if (!real || !charge(command)) return 75;
    argv[0] = (char *)real;
    if (strcmp(command, "plan-session") && strcmp(command, "selection-session") &&
        strcmp(command, "check-contract-proof-stream")) {
        execv(real, argv); perror("compiler exec"); return 127;
    }
    int pipefd[2];
    if (pipe(pipefd)) return 75;
    pid_t child = fork();
    if (child < 0) return 75;
    if (!child) {
        close(pipefd[1]);
        if (dup2(pipefd[0], STDIN_FILENO) < 0) _exit(127);
        close(pipefd[0]); execv(real, argv); _exit(127);
    }
    close(pipefd[0]); signal(SIGPIPE, SIG_IGN);
    char *line = NULL; size_t capacity = 0; ssize_t size; int failed = 0;
    char request[128];
    if (snprintf(request, sizeof(request), "%s:request", command) >= (int)sizeof(request)) failed = 1;
    while (!failed && (size = getline(&line, &capacity, stdin)) >= 0) {
        if (size > 128000000 || !charge(request)) { failed = 1; break; }
        for (ssize_t offset = 0; offset < size;) {
            ssize_t written = write(pipefd[1], line + offset, (size_t)(size - offset));
            if (written < 0 && errno == EINTR) continue;
            if (written <= 0) { failed = 1; break; }
            offset += written;
        }
    }
    free(line); close(pipefd[1]);
    if (failed) kill(child, SIGKILL);
    int status = 0;
    while (waitpid(child, &status, 0) < 0) if (errno != EINTR) return 75;
    return failed ? 75 : WIFEXITED(status) ? WEXITSTATUS(status) : 75;
}

#define _DEFAULT_SOURCE /* usleep() under -std=c99 */

#include <sys/mman.h>
#include <fcntl.h>
#include <unistd.h>
#include <string.h>
#include <stdio.h>

#include "world.h"

/**
 * @brief Generic shared memory initializer. 
 * 
 * @param name 
 * @param size 
 * @return void* 
 */
void* InitSharedMemory(const char *name, size_t size) {
    int fd = shm_open(name, O_RDWR, 0666);
    if (fd < 0) {
        perror("shm_open failed");
        return MAP_FAILED;
    }

    // mmap returns a void*
    void *map_ptr = mmap(NULL, size,
                        PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);

    if (map_ptr == MAP_FAILED) {
        perror("mmap failed");
        close(fd); // Must close the fd even if mmap fails
        return MAP_FAILED;
    }

    // We successfully mapped the memory. We don't need the file descriptor anymore.
    close(fd);
    return map_ptr;
}

/* Sequence markers written by the Python SHMWrapper (see app/shm.py). */
enum {
    SHM_IDLE = 0,
    SHM_WRITING = 1,
    SHM_FINISHED = 2,
    SHM_READ = 3,
};

bool ReadMapData(Map *out) {
    static Map *shared = NULL;

    if (shared == NULL) {
        void *ptr = InitSharedMemory("map_shm", sizeof(Map));
        if (ptr == MAP_FAILED) {
            return false;
        }
        shared = (Map *)ptr;
    }

    /* Wait (briefly) for the writer to finish, copy, then confirm no torn read
       before acknowledging so the Python side can clean the block up. */
    for (int attempt = 0; attempt < 200; attempt++) {
        uint32_t before = __atomic_load_n(&shared->sequence, __ATOMIC_ACQUIRE);
        if (before != SHM_FINISHED) {
            usleep(1000);
            continue;
        }

        memcpy(out, shared, sizeof(Map));

        uint32_t after = __atomic_load_n(&shared->sequence, __ATOMIC_ACQUIRE);
        if (before == after) {
            __atomic_store_n(&shared->sequence, (uint32_t)SHM_READ,
                             __ATOMIC_RELEASE);
            return true;
        }
    }
    return false;
}
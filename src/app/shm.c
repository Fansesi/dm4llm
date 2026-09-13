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
    int fd = shm_open(name, O_RDONLY, 0666);
    if (fd < 0) {
        perror("shm_open failed");
        return MAP_FAILED;
    }

    // mmap returns a void*
    void *map_ptr = mmap(NULL, size,
                        PROT_READ, MAP_SHARED, fd, 0);

    if (map_ptr == MAP_FAILED) {
        perror("mmap failed");
        close(fd); // Must close the fd even if mmap fails
        return MAP_FAILED;
    }

    // We successfully mapped the memory. We don't need the file descriptor anymore.
    close(fd);
    return map_ptr;
}

Map ReadMapData() {
    Map map;

}
/**
 * @file test_shared_mem.c
 * @author Fansesi
 * @brief Standalone test for shared memory read and write.
 * @date 2026-09-13
 * 
 * @copyright Copyright (c) 2026
 * 
 * To compile, just run `gcc src/app/test/test_shared_mem.c -o bin/test_shared_mem`.
 * Then, `uv run python test/test_shared_mem.py` to see the memcpy's.
 */

#include <stdio.h>
#include <stdint.h>
#include <fcntl.h>
#include <sys/mman.h>
#include <unistd.h>
#include <stdbool.h>

typedef struct {
    uint32_t sequence;    // Sequence counter for torn-read detection
    uint32_t shutdown;    // 1 if Python requests termination
    
    // Static game layout
    int room_count;
    struct {
        char id[32];
        int grid_x, grid_y;
    } rooms[64];
    
    // Dynamic actor state
    float player_x;
    float player_y;
} SharedGameState;

SharedGameState *shm_state = NULL;

bool InitSharedMemory(const char *name) {
    int fd = shm_open(name, O_RDONLY, 0666);
    if (fd < 0) return false;

    shm_state = (SharedGameState *)mmap(NULL, sizeof(SharedGameState),
                                        PROT_READ, MAP_SHARED, fd, 0);
    close(fd);
    return (shm_state != MAP_FAILED);
}

bool ReadLatestState(SharedGameState *out) {
    if (!shm_state) return false;

    for (int retry = 0; retry < 3; retry++) {
        uint32_t seq1 = __atomic_load_n(&shm_state->sequence, __ATOMIC_ACQUIRE);
        
        // If odd, Python is actively writing
        if (seq1 & 1) continue;

        // Copy entire payload to local memory
        *out = *shm_state;

        uint32_t seq2 = __atomic_load_n(&shm_state->sequence, __ATOMIC_ACQUIRE);

        // If sequence didn't change, read was clean
        if (seq1 == seq2) {
            return true;
        }
    }
    return false; // Fall back to previous frame's data
}

int main(void) {
    if (!InitSharedMemory("test_game_state")) {return -1;}
    SharedGameState state;
    bool changed = false;
    
    while (true) {
        changed = ReadLatestState(&state);
        if (changed) {
            printf("(%f, %f)\n", state.player_x, state.player_y);
        } else {
            printf("no change");
        }
        if (state.shutdown) {break;}
    }
    
    return 0;
}
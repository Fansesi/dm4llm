#pragma once
#include "raylib.h"
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define PLAYER_RADIUS 0.35f
#define PLAYER_SPEED 4.5f
#define MAX_ACTORS 16

/* Field order must match SHMActorPayload / the Python struct format.
   sequence/shutdown are the shared-memory header written by SHMWrapper. */
typedef struct {
    uint32_t sequence;
    uint32_t shutdown;
    char name[32];
    int room_loc[2];
    int grid_loc[2];
    char animation_id[32];
    int is_active;
} ActorData;

_Static_assert(sizeof(ActorData) == 92, "ActorData must match SHMActorPayload");
_Static_assert(offsetof(ActorData, name) == 8, "name offset must be 8");
_Static_assert(offsetof(ActorData, room_loc) == 40, "room_loc offset must be 40");
_Static_assert(offsetof(ActorData, grid_loc) == 48, "grid_loc offset must be 48");
_Static_assert(offsetof(ActorData, animation_id) == 56, "animation_id offset must be 56");
_Static_assert(offsetof(ActorData, is_active) == 88, "is_active offset must be 88");

typedef struct {
    Vector3 position;
    Vector3 targetPosition;
    /* Optional doorway the character walks through before the target cell. */
    Vector3 viaPosition;
    bool hasTarget;
    bool hasVia;
    float currentYaw;
    float targetYaw;
    float walkCycle;
    bool isMoving;
} ProceduralCharacter;

Vector3 MoveWithSliding(Vector3 current, Vector3 delta);
void DrawProceduralCharacter(ProceduralCharacter *actor);

/* Copy the latest state for `actorSHMName` out of its block. Non-blocking:
   returns false while the block is missing or holds nothing new, so callers
   keep rendering the last state they saw. */
bool ReadActorData(ActorData *out, const char *actorSHMName);
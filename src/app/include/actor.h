#pragma once
#include "raylib.h"

#define PLAYER_RADIUS 0.35f
#define PLAYER_SPEED 4.5f

typedef struct {
    Vector3 position;
    Vector3 targetPosition;
    bool hasTarget;
    float currentYaw;
    float targetYaw;
    float walkCycle;
    bool isMoving;
} ProceduralCharacter;

Vector3 MoveWithSliding(Vector3 current, Vector3 delta);
void DrawProceduralCharacter(ProceduralCharacter *actor);
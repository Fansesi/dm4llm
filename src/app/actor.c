#include <math.h>

#include "raylib.h"
#include "raymath.h"
#include "rlgl.h"

#include "actor.h"
#include "world.h"


Vector3 MoveWithSliding(Vector3 current, Vector3 delta) {
    Vector3 stepX = current;
    stepX.x += delta.x;
    if (!CheckPlayerWallCollision(stepX)) current.x = stepX.x;

    Vector3 stepZ = current;
    stepZ.z += delta.z;
    if (!CheckPlayerWallCollision(stepZ)) current.z = stepZ.z;

    return current;
}

void DrawProceduralCharacter(ProceduralCharacter *actor) {
    const Color skinColor  = (Color){ 230, 190, 160, 255 };
    const Color shirtColor = (Color){ 55, 95, 140, 255 };
    const Color pantsColor = (Color){ 40, 45, 55, 255 };
    const Color shoeColor  = (Color){ 25, 20, 20, 255 };
    const Color hairColor  = (Color){ 45, 30, 20, 255 };

    float legStride = 0.0f;
    float armStride = 0.0f;
    float verticalBob = 0.0f;
    float shoulderRoll = 0.0f;

    if (actor->isMoving) {
        float w = actor->walkCycle;
        legStride    = sinf(w) * 0.28f;
        armStride    = sinf(w) * 0.24f;
        verticalBob  = fabsf(sinf(w)) * 0.045f;
        shoulderRoll = sinf(w) * 3.5f;
    }

    rlPushMatrix();
    rlTranslatef(actor->position.x, actor->position.y, actor->position.z);
    rlRotatef(actor->currentYaw, 0.0f, 1.0f, 0.0f);

    // Feet
    float leftFootZ  =  legStride;
    float rightFootZ = -legStride;
    float leftFootY  = (actor->isMoving && legStride > 0.0f) ? 0.08f + legStride * 0.25f : 0.08f;
    float rightFootY = (actor->isMoving && rightFootZ > 0.0f) ? 0.08f - legStride * 0.25f : 0.08f;

    DrawCube((Vector3){ -0.16f, leftFootY, leftFootZ }, 0.13f, 0.10f, 0.26f, shoeColor);
    DrawCube((Vector3){  0.16f, rightFootY, rightFootZ }, 0.13f, 0.10f, 0.26f, shoeColor);

    // Legs / Pelvis
    DrawCylinder((Vector3){ -0.16f, 0.10f, leftFootZ * 0.5f }, 0.08f, 0.09f, 0.65f, 10, pantsColor);
    DrawCylinder((Vector3){  0.16f, 0.10f, rightFootZ * 0.5f }, 0.08f, 0.09f, 0.65f, 10, pantsColor);
    DrawCube((Vector3){ 0.0f, 0.78f + verticalBob, 0.0f }, 0.44f, 0.18f, 0.26f, pantsColor);

    // Torso and Shoulders
    rlPushMatrix();
    rlTranslatef(0.0f, 1.12f + verticalBob, 0.0f);
    rlRotatef(shoulderRoll, 0.0f, 1.0f, 0.0f);

    DrawCube((Vector3){ 0.0f, 0.0f, 0.0f }, 0.52f, 0.52f, 0.28f, shirtColor);
    DrawCubeWires((Vector3){ 0.0f, 0.0f, 0.0f }, 0.52f, 0.52f, 0.28f, (Color){ 30, 50, 75, 255 });

    // Arms & Hands
    DrawCylinder((Vector3){ -0.32f, -0.28f, -armStride }, 0.065f, 0.07f, 0.48f, 8, shirtColor);
    DrawSphere((Vector3){ -0.32f, -0.34f, -armStride }, 0.065f, skinColor);

    DrawCylinder((Vector3){  0.32f, -0.28f,  armStride }, 0.065f, 0.07f, 0.48f, 8, shirtColor);
    DrawSphere((Vector3){  0.32f, -0.34f,  armStride }, 0.065f, skinColor);

    // Head and Neck
    DrawCylinder((Vector3){ 0.0f, 0.26f, 0.0f }, 0.06f, 0.06f, 0.10f, 8, skinColor);
    DrawSphere((Vector3){ 0.0f, 0.44f, 0.0f }, 0.19f, skinColor);
    DrawSphere((Vector3){ 0.0f, 0.47f, -0.03f }, 0.18f, hairColor);
    DrawCube((Vector3){ 0.0f, 0.43f, 0.19f }, 0.05f, 0.08f, 0.06f, skinColor);

    rlPopMatrix();
    rlPopMatrix();
}

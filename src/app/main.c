#include "raylib.h"
#include "raymath.h"
#include "rlgl.h"
#include <stdbool.h>
#include <stdlib.h>
#include <math.h>

#include "world.h"
#include "actor.h"

#define CAMERA_PAN_SPEED 10.0f


int main(void) {
    const int screenWidth = 1280;
    const int screenHeight = 720;
    InitWindow(screenWidth, screenHeight, "Game");
    SetTargetFPS(60);

    Map map = { 0 };
    Room rooms[MAX_ROOMS];
    int roomCount = 0;
    bool map_ready = false;

    ProceduralCharacter actor = {
        .position = { 0 },
        .targetPosition = { 0 },
        .hasTarget = false,
        .currentYaw = 0.0f,
        .targetYaw = 0.0f,
        .walkCycle = 0.0f,
        .isMoving = false
    };

    // Camera initial setup (independent of actor)
    Camera3D camera = { 0 };
    camera.target = (Vector3){ 5.0f * CELL_SIZE, 0.0f, 4.0f * CELL_SIZE };
    camera.position = (Vector3){ camera.target.x, 15.5f, camera.target.z };
    camera.up = (Vector3){ 0.0f, 0.0f, -1.0f };
    camera.fovy = 46.0f;
    camera.projection = CAMERA_PERSPECTIVE;

    Color wallColor = (Color){ 42, 48, 60, 255 };
    Color wallTopColor = (Color){ 70, 80, 95, 255 };
    Color lintelColor = (Color){ 80, 90, 105, 255 };

    while (!WindowShouldClose()) {
        float dt = GetFrameTime();

        // 0. Load the map from shared memory once Python has written it.
        if (!map_ready && ReadMapData(&map)) {
            roomCount = map.room_count;
            if (roomCount > MAX_ROOMS) roomCount = MAX_ROOMS;

            for (int i = 0; i < roomCount; i++) {
                rooms[i] = map.rooms[i];
                CarveRoom(rooms[i], i + 1);
            }
            GenerateWalls();
            AddDoors(rooms, roomCount);
            BuildCollisionGeometry();

            if (roomCount > 0) {
                actor.position = (Vector3){
                    (rooms[0].x + rooms[0].w / 2.0f) * CELL_SIZE,
                    0.0f,
                    (rooms[0].y + rooms[0].h / 2.0f) * CELL_SIZE
                };
                actor.targetPosition = actor.position;
            }
            map_ready = true;
        }

        // 1. WASD Camera Panning
        Vector3 camPan = { 0 };
        if (IsKeyDown(KEY_W)) camPan.z -= 1.0f;
        if (IsKeyDown(KEY_S)) camPan.z += 1.0f;
        if (IsKeyDown(KEY_A)) camPan.x -= 1.0f;
        if (IsKeyDown(KEY_D)) camPan.x += 1.0f;

        if (Vector3Length(camPan) > 0.0f) {
            camPan = Vector3Normalize(camPan);
            Vector3 camDelta = Vector3Scale(camPan, CAMERA_PAN_SPEED * dt);
            camera.position = Vector3Add(camera.position, camDelta);
            camera.target = Vector3Add(camera.target, camDelta);
        }

        // 2. Mouse Raycast to Ground Plane (Y = 0)
        if (IsMouseButtonPressed(MOUSE_BUTTON_LEFT)) {
            Ray ray = GetMouseRay(GetMousePosition(), camera);

            // Plane intersection: ray.position.y + t * ray.direction.y = 0
            if (fabsf(ray.direction.y) > 0.0001f) {
                float t = -ray.position.y / ray.direction.y;
                if (t >= 0.0f) {
                    Vector3 groundHit = Vector3Add(ray.position, Vector3Scale(ray.direction, t));
                    actor.targetPosition = (Vector3){ groundHit.x, 0.0f, groundHit.z };
                    actor.hasTarget = true;
                }
            }
        }

        // 3. Autonomous Character Navigation
        if (actor.hasTarget) {
            Vector3 diff = Vector3Subtract(actor.targetPosition, actor.position);
            diff.y = 0.0f;
            float dist = Vector3Length(diff);

            if (dist > 0.12f) {
                actor.isMoving = true;
                Vector3 dir = Vector3Scale(diff, 1.0f / dist);
                Vector3 step = Vector3Scale(dir, PLAYER_SPEED * dt);

                // Prevent overshoot on final step
                if (Vector3Length(step) > dist) step = diff;

                actor.position = MoveWithSliding(actor.position, step);
                actor.targetYaw = atan2f(dir.x, dir.z) * RAD2DEG;

                actor.walkCycle += dt * (PLAYER_SPEED * 2.2f);
                if (actor.walkCycle > 2.0f * PI) actor.walkCycle -= 2.0f * PI;
            } else {
                actor.isMoving = false;
                actor.hasTarget = false;
                actor.walkCycle = Lerp(actor.walkCycle, 0.0f, 10.0f * dt);
            }
        } else {
            actor.isMoving = false;
            actor.walkCycle = Lerp(actor.walkCycle, 0.0f, 10.0f * dt);
        }

        actor.currentYaw = Lerp(actor.currentYaw, actor.targetYaw, 14.0f * dt);

        // 4. Render Pass
        BeginDrawing();
        ClearBackground((Color){ 15, 17, 22, 255 });

        BeginMode3D(camera);

        // Floors
        for (int y = 0; y < GRID_ROWS; y++) {
            for (int x = 0; x < GRID_COLS; x++) {
                int id = grid[y][x];
                if (id > 0) {
                    Vector3 floorPos = { (x + 0.5f) * CELL_SIZE, -0.05f, (y + 0.5f) * CELL_SIZE };
                    DrawCube(floorPos, CELL_SIZE, 0.1f, CELL_SIZE, (Color) {240.0, 240.0, 240.0, 255.0});
                    DrawCubeWires(floorPos, CELL_SIZE, 0.1f, CELL_SIZE, (Color){ 0, 0, 0, 30 });
                }
            }
        }

        // Horizontal Walls
        for (int y = 0; y <= GRID_ROWS; y++) {
            for (int x = 0; x < GRID_COLS; x++) {
                Vector3 center = { (x + 0.5f) * CELL_SIZE, WALL_HEIGHT / 2.0f, y * CELL_SIZE };
                if (hEdges[y][x] == EDGE_WALL) {
                    DrawCube(center, CELL_SIZE, WALL_HEIGHT, WALL_THICK, wallColor);
                    DrawCubeWires(center, CELL_SIZE, WALL_HEIGHT, WALL_THICK, wallTopColor);
                } else if (hEdges[y][x] == EDGE_DOOR) {
                    Vector3 lintelCenter = { center.x, WALL_HEIGHT - 0.35f, center.z };
                    DrawCube(lintelCenter, CELL_SIZE, 0.7f, WALL_THICK, lintelColor);
                }
            }
        }

        // Vertical Walls
        for (int y = 0; y < GRID_ROWS; y++) {
            for (int x = 0; x <= GRID_COLS; x++) {
                Vector3 center = { x * CELL_SIZE, WALL_HEIGHT / 2.0f, (y + 0.5f) * CELL_SIZE };
                if (vEdges[y][x] == EDGE_WALL) {
                    DrawCube(center, WALL_THICK, WALL_HEIGHT, CELL_SIZE, wallColor);
                    DrawCubeWires(center, WALL_THICK, WALL_HEIGHT, CELL_SIZE, wallTopColor);
                } else if (vEdges[y][x] == EDGE_DOOR) {
                    Vector3 lintelCenter = { center.x, WALL_HEIGHT - 0.35f, center.z };
                    DrawCube(lintelCenter, WALL_THICK, 0.7f, CELL_SIZE, lintelColor);
                }
            }
        }

        // Target waypoint marker
        if (actor.hasTarget) {
            DrawCylinder(
                (Vector3){ actor.targetPosition.x, 0.02f, actor.targetPosition.z },
                0.28f, 0.28f, 0.02f, 16, (Color){ 230, 200, 50, 180 }
            );
        }

        if (map_ready) {
            DrawProceduralCharacter(&actor);
        }

        EndMode3D();

        DrawText("WASD: Pan Camera | Left Click: Set AI Target", 20, 20, 18, RAYWHITE);
        if (map_ready) {
            DrawText(TextFormat("Rooms: %d", roomCount), 20, 44, 18, RAYWHITE);
        } else {
            DrawText("Waiting for map_shm...", 20, 44, 18, YELLOW);
        }
        DrawFPS(screenWidth - 90, 20);

        EndDrawing();
    }

    CloseWindow();
    return 0;
}
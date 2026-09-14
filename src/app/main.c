#include "raylib.h"
#include "raymath.h"
#include "rlgl.h"
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

#include "world.h"
#include "actor.h"

#define CAMERA_PAN_SPEED 10.0f


/* Ease a character toward its next waypoint: the doorway (when it changed
   rooms) and then the target cell. Both straight segments stay inside a room,
   so no wall collision is needed. */
static void UpdateCharacter(ProceduralCharacter *character, float dt) {
    if (!character->hasTarget) {
        character->isMoving = false;
        character->walkCycle = Lerp(character->walkCycle, 0.0f, 10.0f * dt);
        character->currentYaw = Lerp(character->currentYaw, character->targetYaw, 14.0f * dt);
        return;
    }

    Vector3 goal = character->hasVia ? character->viaPosition
                                     : character->targetPosition;
    Vector3 diff = Vector3Subtract(goal, character->position);
    diff.y = 0.0f;
    float dist = Vector3Length(diff);

    if (dist > 0.05f) {
        Vector3 dir = Vector3Scale(diff, 1.0f / dist);
        Vector3 step = Vector3Scale(dir, PLAYER_SPEED * dt);
        if (Vector3Length(step) > dist) step = diff;

        character->position = Vector3Add(character->position, step);
        character->targetYaw = atan2f(dir.x, dir.z) * RAD2DEG;
        character->isMoving = true;
        character->walkCycle += dt * (PLAYER_SPEED * 2.2f);
        if (character->walkCycle > 2.0f * PI) character->walkCycle -= 2.0f * PI;
    } else {
        character->position = goal;
        if (character->hasVia) {
            // Reached the doorway; the next frames head for the target cell.
            character->hasVia = false;
        } else {
            character->isMoving = false;
            character->hasTarget = false;
            character->walkCycle = Lerp(character->walkCycle, 0.0f, 10.0f * dt);
        }
    }
    character->currentYaw = Lerp(character->currentYaw, character->targetYaw, 14.0f * dt);
}


/* Room whose fine top-left corner matches the actor's reported room_loc. */
static Room *FindRoomAt(Room *rooms, int roomCount, int x, int y) {
    for (int i = 0; i < roomCount; i++) {
        if (rooms[i].x == x && rooms[i].y == y) return &rooms[i];
    }
    return NULL;
}


/* Midpoint (world units) of the door cell joining two adjacent rooms. Returns
   false when the rooms do not touch or no door lies on their shared edge. */
static bool FindDoorBetween(Room *a, Room *b, Vector3 *out) {
    /* Side by side: the boundary is a vertical grid line. */
    if (a->x + a->w == b->x || b->x + b->w == a->x) {
        int boundary = (a->x + a->w == b->x) ? b->x : a->x;
        int rowLo = (a->y > b->y) ? a->y : b->y;
        int rowHi = (a->y + a->h < b->y + b->h) ? a->y + a->h : b->y + b->h;
        if (boundary >= 0 && boundary <= GRID_COLS) {
            for (int row = rowLo; row < rowHi; row++) {
                if (row < 0 || row >= GRID_ROWS) continue;
                if (vEdges[row][boundary] == EDGE_DOOR) {
                    *out = (Vector3){ boundary * CELL_SIZE, 0.0f,
                                      (row + 0.5f) * CELL_SIZE };
                    return true;
                }
            }
        }
    }

    /* Stacked: the boundary is a horizontal grid line. */
    if (a->y + a->h == b->y || b->y + b->h == a->y) {
        int boundary = (a->y + a->h == b->y) ? b->y : a->y;
        int colLo = (a->x > b->x) ? a->x : b->x;
        int colHi = (a->x + a->w < b->x + b->w) ? a->x + a->w : b->x + b->w;
        if (boundary >= 0 && boundary <= GRID_ROWS) {
            for (int col = colLo; col < colHi; col++) {
                if (col < 0 || col >= GRID_COLS) continue;
                if (hEdges[boundary][col] == EDGE_DOOR) {
                    *out = (Vector3){ (col + 0.5f) * CELL_SIZE, 0.0f,
                                      boundary * CELL_SIZE };
                    return true;
                }
            }
        }
    }
    return false;
}


/* "room_heat_engine" -> "Heat Engine Room", for on-floor labels. */
static void RoomDisplayName(const char *id, char *out, int outSize) {
    const char *name = id;
    if (strncmp(id, "room_", 5) == 0) name = id + 5;

    int written = 0;
    bool startOfWord = true;
    for (int i = 0; name[i] != '\0' && written < outSize - 6; i++) {
        char c = name[i];
        if (c == '_') {
            out[written++] = ' ';
            startOfWord = true;
            continue;
        }
        if (startOfWord && c >= 'a' && c <= 'z') c = (char)(c - 'a' + 'A');
        out[written++] = c;
        startOfWord = false;
    }
    const char *suffix = " Room";
    for (int i = 0; suffix[i] != '\0' && written < outSize - 1; i++) {
        out[written++] = suffix[i];
    }
    out[written] = '\0';
}


/* Draw each room's name over its floor. The room is projected to the screen
   and the text rotated to read along the room's long axis, so its long sides
   run up/down and its short sides left/right relative to the text. */
static void DrawRoomLabels(Room *rooms, int roomCount, Camera3D camera) {
    Font font = GetFontDefault();
    const float refSize = 20.0f;
    const float spacing = 1.0f;
    const Color labelColor = (Color){ 70, 80, 95, 255 };

    for (int i = 0; i < roomCount; i++) {
        char label[48];
        RoomDisplayName(rooms[i].id, label, sizeof(label));
        if (label[0] == '\0') continue;

        Vector2 p0 = GetWorldToScreen(
            (Vector3){ rooms[i].x * CELL_SIZE, 0.0f,
                       rooms[i].y * CELL_SIZE }, camera);
        Vector2 p1 = GetWorldToScreen(
            (Vector3){ (rooms[i].x + rooms[i].w) * CELL_SIZE, 0.0f,
                       (rooms[i].y + rooms[i].h) * CELL_SIZE }, camera);

        float pw = fabsf(p1.x - p0.x);
        float ph = fabsf(p1.y - p0.y - 1e-4);
        float longPx = fmaxf(pw, ph);
        float shortPx = fminf(pw, ph);

        float refW = MeasureTextEx(font, label, refSize, spacing).x;
        if (refW <= 0.0f) continue;

        // Largest size that still fits the room: 85% of the long axis, but
        // never more than half the short axis.
        float fontPx = refSize * (longPx * 0.85f / refW);
        float cap = shortPx * 0.5f;
        if (fontPx > cap) fontPx = cap;
        if (fontPx < 9.0f) continue;  // too small to read

        Vector2 centre = { (p0.x + p1.x) / 2.0f, (p0.y + p1.y) / 2.0f };
        Vector2 size = MeasureTextEx(font, label, fontPx, spacing);
        float rotation = (ph > pw) ? 90.0f : 0.0f;

        // NOTE(burak): raylib's DrawTextPro takes rotation BEFORE fontSize.
        DrawTextPro(font, label, centre,
                    (Vector2){ size.x / 2.0f, size.y / 2.0f }, rotation,
                    fontPx, spacing, labelColor);
    }
}


int main(int argc, char **argv) {
    const int screenWidth = 1280;
    const int screenHeight = 720;
    InitWindow(screenWidth, screenHeight, "Game");
    SetTargetFPS(60);

    /* Each argv entry is an actor's shared-memory block name (see bridge.py). */
    const char *actorNames[MAX_ACTORS];
    int actorCount = 0;
    for (int i = 1; i < argc && actorCount < MAX_ACTORS; i++) {
        actorNames[actorCount++] = argv[i];
    }

    Map map = { 0 };
    Room rooms[MAX_ROOMS];
    int roomCount = 0;
    bool map_ready = false;

    ActorData actorStates[MAX_ACTORS] = { 0 };
    ProceduralCharacter characters[MAX_ACTORS] = { 0 };
    bool actorSeen[MAX_ACTORS] = { 0 };
    int prevRoomLoc[MAX_ACTORS][2] = { 0 };

    // Camera initial setup (independent of actor)
    Camera3D camera = { 0 };
    camera.target = (Vector3){ 10.0f * CELL_SIZE, 0.0f, 10.0f * CELL_SIZE };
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

        // 2. Actors: pull the latest state, then walk toward the target cell.
        for (int i = 0; i < actorCount; i++) {
            ActorData latest;
            if (ReadActorData(&latest, actorNames[i])) {
                Vector3 cell = {
                    (latest.grid_loc[0] + 0.5f) * CELL_SIZE, 0.0f,
                    (latest.grid_loc[1] + 0.5f) * CELL_SIZE
                };
                actorStates[i] = latest;
                characters[i].targetPosition = cell;

                if (!actorSeen[i]) {
                    // First state: appear exactly where Python put the actor.
                    characters[i].position = cell;
                    actorSeen[i] = true;
                } else {
                    characters[i].hasTarget = true;
                    characters[i].hasVia = false;

                    // On a room change, walk through the door joining the two
                    // rooms so both straight segments stay inside a room.
                    if (latest.room_loc[0] != prevRoomLoc[i][0] ||
                        latest.room_loc[1] != prevRoomLoc[i][1]) {
                        Room *from = FindRoomAt(rooms, roomCount,
                                                prevRoomLoc[i][0], prevRoomLoc[i][1]);
                        Room *to = FindRoomAt(rooms, roomCount,
                                              latest.room_loc[0], latest.room_loc[1]);
                        Vector3 door;
                        if (from != NULL && to != NULL &&
                            FindDoorBetween(from, to, &door)) {
                            characters[i].viaPosition = door;
                            characters[i].hasVia = true;
                        }
                    }
                }

                prevRoomLoc[i][0] = latest.room_loc[0];
                prevRoomLoc[i][1] = latest.room_loc[1];
            }
            UpdateCharacter(&characters[i], dt);
        }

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

        if (map_ready) {
            for (int i = 0; i < actorCount; i++) {
                if (actorSeen[i]) DrawProceduralCharacter(&characters[i]);
            }
        }

        EndMode3D();

        // Room names, projected onto each room's floor.
        if (map_ready) {
            DrawRoomLabels(rooms, roomCount, camera);
        }

        // Name tags above each character.
        for (int i = 0; i < actorCount; i++) {
            if (!actorSeen[i]) continue;
            Vector3 head = characters[i].position;
            head.y = 2.3f;
            Vector2 screen = GetWorldToScreen(head, camera);
            const char *name = actorStates[i].name;
            DrawText(name, (int)screen.x - MeasureText(name, 16) / 2,
                     (int)screen.y, 16, RAYWHITE);
        }

        DrawText("WASD: Pan Camera", 20, 20, 18, RAYWHITE);
        if (map_ready) {
            DrawText(TextFormat("Rooms: %d | Actors: %d", roomCount, actorCount),
                     20, 44, 18, RAYWHITE);
        } else {
            DrawText("Waiting for map_shm...", 20, 44, 18, YELLOW);
        }
        DrawFPS(screenWidth - 90, 20);

        EndDrawing();
    }

    CloseWindow();
    return 0;
}
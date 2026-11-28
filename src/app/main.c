#include "raylib.h"
#include "raymath.h"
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


static void CopySharedString(char *out, size_t outSize,
                             const char *input, size_t inputSize) {
    size_t length = 0;
    while (length < inputSize && length + 1 < outSize &&
           input[length] != '\0') {
        length++;
    }
    memcpy(out, input, length);
    out[length] = '\0';
}


/* Keep each room label inside its room, rotating it along the long axis. */
static void DrawRoomLabels(Room *rooms, int roomCount, Camera2D camera,
                           const Room *focusedRoom) {
    Font font = GetFontDefault();
    const float refFontSize = 20.0f;
    const float spacing = 1.0f;
    const float margin = 4.0f;
    const Color labelColor = (Color){ 70, 80, 95, 255 };

    for (int i = 0; i < roomCount; i++) {
        if (focusedRoom != NULL && &rooms[i] != focusedRoom) continue;
        char label[48];
        char id[sizeof(rooms[i].id) + 1];
        CopySharedString(id, sizeof(id), rooms[i].id, sizeof(rooms[i].id));
        RoomDisplayName(id, label, sizeof(label));
        if (label[0] == '\0') continue;

        Vector2 p0 = GetWorldToScreen2D(
            (Vector2){ rooms[i].x * CELL_SIZE, rooms[i].y * CELL_SIZE },
            camera);
        Vector2 p1 = GetWorldToScreen2D(
            (Vector2){ (rooms[i].x + rooms[i].w) * CELL_SIZE,
                       (rooms[i].y + rooms[i].h) * CELL_SIZE }, camera);

        float pw = fabsf(p1.x - p0.x);
        float ph = fabsf(p1.y - p0.y);
        bool vertical = ph > pw;
        float availableWidth = (vertical ? ph : pw) - 2.0f * margin;
        float availableHeight = (vertical ? pw : ph) - 2.0f * margin;
        if (availableWidth <= 0.0f || availableHeight <= 0.0f) continue;

        Vector2 refSize = MeasureTextEx(font, label, refFontSize, spacing);
        if (refSize.x <= 0.0f || refSize.y <= 0.0f) continue;

        float fontPx = refFontSize * fminf(availableWidth / refSize.x,
                                           availableHeight / refSize.y);
        if (fontPx > 48.0f) fontPx = 48.0f;
        Vector2 size = MeasureTextEx(font, label, fontPx, spacing);
        while ((size.x > availableWidth || size.y > availableHeight) &&
               fontPx > 7.0f) {
            fontPx *= 0.95f;
            size = MeasureTextEx(font, label, fontPx, spacing);
        }
        if (fontPx < 7.0f || size.x > availableWidth ||
            size.y > availableHeight) continue;

        Vector2 centre = { (p0.x + p1.x) / 2.0f, (p0.y + p1.y) / 2.0f };
        DrawTextPro(font, label, centre,
                    (Vector2){ size.x / 2.0f, size.y / 2.0f },
                    vertical ? 90.0f : 0.0f, fontPx, spacing, labelColor);
    }
}

static void DrawNameTag(const char *text, Vector2 anchor, int fontSize,
                        Color textColor) {
    int textWidth = MeasureText(text, fontSize);
    int left = (int)(anchor.x - textWidth / 2.0f);
    int top = (int)anchor.y;
    DrawRectangle(left - 4, top - 2, textWidth + 8, fontSize + 4,
                  (Color){ 20, 24, 32, 210 });
    DrawText(text, left, top, fontSize, textColor);
}


static void ItemDisplayName(const char *id, char *out, int outSize) {
    const char *name = (strncmp(id, "item_", 5) == 0) ? id + 5 : id;
    int written = 0;
    bool startOfWord = true;
    for (int i = 0; name[i] != '\0' && written < outSize - 1; i++) {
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
    out[written] = '\0';
}


static void DrawItemTags(Room *rooms, int roomCount, Camera2D camera,
                         const Room *focusedRoom) {
    for (int i = 0; i < roomCount; i++) {
        if (focusedRoom != NULL && &rooms[i] != focusedRoom) continue;
        int count = rooms[i].item_count;
        if (count > MAX_ITEMS_PER_ROOM) count = MAX_ITEMS_PER_ROOM;
        for (int j = 0; j < count; j++) {
            char id[sizeof(rooms[i].items[j].id) + 1];
            char label[48];
            CopySharedString(id, sizeof(id), rooms[i].items[j].id,
                             sizeof(rooms[i].items[j].id));
            ItemDisplayName(id, label, sizeof(label));
            Vector2 item = {
                (rooms[i].x + rooms[i].items[j].x + 0.5f) * CELL_SIZE,
                (rooms[i].y + rooms[i].h - rooms[i].items[j].y - 0.5f) *
                    CELL_SIZE
            };
            Vector2 screen = GetWorldToScreen2D(item, camera);
            DrawNameTag(label,
                        (Vector2){ screen.x + 8.0f,
                                   screen.y - 9.0f + j * 18.0f },
                        14, (Color){ 255, 242, 210, 255 });
        }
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
    bool focusCurrentRoom = false;
    bool showItemNames = false;

    Camera2D camera = { 0 };
    camera.target = (Vector2){ 10.0f * CELL_SIZE, 10.0f * CELL_SIZE };
    camera.offset = (Vector2){ screenWidth / 2.0f, screenHeight / 2.0f };
    camera.zoom = fminf(screenWidth / (GRID_COLS * CELL_SIZE),
                        screenHeight / (GRID_ROWS * CELL_SIZE)) * 0.9f;

    Color wallColor = (Color){ 42, 48, 60, 255 };
    Color doorColor = (Color){ 178, 126, 67, 255 };

    while (!WindowShouldClose()) {
        float dt = GetFrameTime();

        bool controlDown = IsKeyDown(KEY_LEFT_CONTROL) ||
                           IsKeyDown(KEY_RIGHT_CONTROL);
        bool shiftDown = IsKeyDown(KEY_LEFT_SHIFT) ||
                         IsKeyDown(KEY_RIGHT_SHIFT);
        if (controlDown && shiftDown && IsKeyPressed(KEY_P)) {
            focusCurrentRoom = !focusCurrentRoom;
        }
        if (controlDown && shiftDown && IsKeyPressed(KEY_I)) {
            showItemNames = !showItemNames;
        }

        // 0. Read initial geometry and subsequent item-location updates.
        if (ReadMapData(&map)) {
            roomCount = map.room_count;
            if (roomCount > MAX_ROOMS) roomCount = MAX_ROOMS;

            for (int i = 0; i < roomCount; i++) {
                rooms[i] = map.rooms[i];
            }
            if (!map_ready) {
                for (int i = 0; i < roomCount; i++) {
                    CarveRoom(rooms[i], i + 1);
                }
                GenerateWalls();
                AddDoors(rooms, roomCount);
                BuildCollisionGeometry();

                if (roomCount > 0) {
                    int minX = rooms[0].x;
                    int minY = rooms[0].y;
                    int maxX = rooms[0].x + rooms[0].w;
                    int maxY = rooms[0].y + rooms[0].h;
                    for (int i = 1; i < roomCount; i++) {
                        if (rooms[i].x < minX) minX = rooms[i].x;
                        if (rooms[i].y < minY) minY = rooms[i].y;
                        if (rooms[i].x + rooms[i].w > maxX)
                            maxX = rooms[i].x + rooms[i].w;
                        if (rooms[i].y + rooms[i].h > maxY)
                            maxY = rooms[i].y + rooms[i].h;
                    }
                    float worldWidth = (maxX - minX) * CELL_SIZE;
                    float worldHeight = (maxY - minY) * CELL_SIZE;
                    camera.target = (Vector2){
                        (minX + maxX) * 0.5f * CELL_SIZE,
                        (minY + maxY) * 0.5f * CELL_SIZE
                    };
                    camera.zoom = fminf(screenWidth / worldWidth,
                                        screenHeight / worldHeight) * 0.9f;
                    if (camera.zoom < 4.0f) camera.zoom = 4.0f;
                    if (camera.zoom > 64.0f) camera.zoom = 64.0f;
                }
            }
            map_ready = true;
        }

        // 1. WASD Camera Panning
        Vector2 camPan = { 0 };
        if (IsKeyDown(KEY_W)) camPan.y -= 1.0f;
        if (IsKeyDown(KEY_S)) camPan.y += 1.0f;
        if (IsKeyDown(KEY_A)) camPan.x -= 1.0f;
        if (IsKeyDown(KEY_D)) camPan.x += 1.0f;
        if (Vector2Length(camPan) > 0.0f) {
            camera.target = Vector2Add(
                camera.target,
                Vector2Scale(Vector2Normalize(camPan), CAMERA_PAN_SPEED * dt));
        }
        float wheel = GetMouseWheelMove();
        if (wheel != 0.0f) {
            camera.zoom *= 1.0f + wheel * 0.1f;
            if (camera.zoom < 4.0f) camera.zoom = 4.0f;
            if (camera.zoom > 64.0f) camera.zoom = 64.0f;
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

        int activeActorIndex = -1;
        for (int i = 0; i < actorCount; i++) {
            if (actorSeen[i] && actorStates[i].is_active) {
                activeActorIndex = i;
            }
        }
        Room *focusedRoom = NULL;
        if (activeActorIndex >= 0) {
            focusedRoom = FindRoomAt(
                rooms, roomCount, actorStates[activeActorIndex].room_loc[0],
                actorStates[activeActorIndex].room_loc[1]);
        }

        // 4. Render Pass
        BeginDrawing();
        ClearBackground((Color){ 15, 17, 22, 255 });

        BeginMode2D(camera);

        // Floor tiles and fine grid.
        for (int y = 0; y < GRID_ROWS; y++) {
            for (int x = 0; x < GRID_COLS; x++) {
                if (grid[y][x] > 0) {
                    Rectangle tile = {
                        x * CELL_SIZE, y * CELL_SIZE, CELL_SIZE, CELL_SIZE
                    };
                    DrawRectangleRec(tile, (Color){ 240, 240, 240, 255 });
                    DrawRectangleLinesEx(
                        tile, 1.0f / camera.zoom, (Color){ 0, 0, 0, 30 });
                }
            }
        }

        // Horizontal walls and door openings.
        for (int y = 0; y <= GRID_ROWS; y++) {
            for (int x = 0; x < GRID_COLS; x++) {
                Vector2 start = { x * CELL_SIZE, y * CELL_SIZE };
                Vector2 end = { (x + 1) * CELL_SIZE, y * CELL_SIZE };
                if (hEdges[y][x] == EDGE_WALL) {
                    DrawLineEx(start, end, WALL_THICK, wallColor);
                } else if (hEdges[y][x] == EDGE_DOOR) {
                    DrawLineEx(start, end, WALL_THICK * 0.45f, doorColor);
                }
            }
        }

        // Vertical walls and door openings.
        for (int y = 0; y < GRID_ROWS; y++) {
            for (int x = 0; x <= GRID_COLS; x++) {
                Vector2 start = { x * CELL_SIZE, y * CELL_SIZE };
                Vector2 end = { x * CELL_SIZE, (y + 1) * CELL_SIZE };
                if (vEdges[y][x] == EDGE_WALL) {
                    DrawLineEx(start, end, WALL_THICK, wallColor);
                } else if (vEdges[y][x] == EDGE_DOOR) {
                    DrawLineEx(start, end, WALL_THICK * 0.45f, doorColor);
                }
            }
        }

        if (map_ready) {
            for (int room = 0; room < roomCount; room++) {
                int count = rooms[room].item_count;
                if (count > MAX_ITEMS_PER_ROOM) count = MAX_ITEMS_PER_ROOM;
                for (int item = 0; item < count; item++) {
                    Vector2 pos = {
                        (rooms[room].x + rooms[room].items[item].x + 0.5f) *
                            CELL_SIZE,
                        (rooms[room].y + rooms[room].h -
                         rooms[room].items[item].y - 0.5f) * CELL_SIZE
                    };
                    DrawCircleV(pos, 0.34f, (Color){ 65, 47, 28, 255 });
                    DrawCircleV(pos, 0.24f, (Color){ 226, 164, 77, 255 });
                }
            }
            for (int i = 0; i < actorCount; i++) {
                if (!actorSeen[i]) continue;
                Vector2 pos = {
                    characters[i].position.x, characters[i].position.z
                };
                DrawCircleV(pos, PLAYER_RADIUS, (Color){ 35, 75, 120, 255 });
                DrawCircleV(pos, PLAYER_RADIUS * 0.65f,
                            (Color){ 104, 173, 235, 255 });
            }
        }

        if (focusCurrentRoom && focusedRoom != NULL) {
            Color hiddenRoomColor = (Color){ 15, 17, 22, 255 };
            for (int i = 0; i < roomCount; i++) {
                if (&rooms[i] == focusedRoom) continue;
                DrawRectangleRec(
                    (Rectangle){
                        rooms[i].x * CELL_SIZE,
                        rooms[i].y * CELL_SIZE,
                        rooms[i].w * CELL_SIZE,
                        rooms[i].h * CELL_SIZE
                    },
                    hiddenRoomColor);
            }
        }

        EndMode2D();

        if (map_ready) {
            const Room *labelRoom =
                focusCurrentRoom ? focusedRoom : NULL;
            DrawRoomLabels(rooms, roomCount, camera, labelRoom);
            if (showItemNames) {
                DrawItemTags(rooms, roomCount, camera, labelRoom);
            }
        }

        // Keep actor labels at a readable screen-space size.
        for (int i = 0; i < actorCount; i++) {
            if (!actorSeen[i]) continue;
            if (focusCurrentRoom && focusedRoom != NULL &&
                (actorStates[i].room_loc[0] != focusedRoom->x ||
                 actorStates[i].room_loc[1] != focusedRoom->y)) {
                continue;
            }
            char name[sizeof(actorStates[i].name) + 1];
            CopySharedString(name, sizeof(name), actorStates[i].name,
                             sizeof(actorStates[i].name));
            Vector2 screen = GetWorldToScreen2D(
                (Vector2){ characters[i].position.x,
                           characters[i].position.z }, camera);
            DrawNameTag(name, (Vector2){ screen.x, screen.y - 28.0f },
                        16, RAYWHITE);
        }

        DrawText("WASD: Pan | Wheel: Zoom | Ctrl+Shift+P: Focus room",
                 20, 20, 18, RAYWHITE);
        DrawText(TextFormat("Ctrl+Shift+I: Item names %s",
                            showItemNames ? "ON" : "OFF"),
                 20, 44, 18, RAYWHITE);
        if (map_ready) {
            DrawText(TextFormat("Rooms: %d | Actors: %d", roomCount, actorCount),
                     20, 68, 18, RAYWHITE);
        } else {
            DrawText("Waiting for map_shm...", 20, 68, 18, YELLOW);
        }
        DrawFPS(screenWidth - 90, 20);

        EndDrawing();
    }

    CloseWindow();
    return 0;
}
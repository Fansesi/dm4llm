#include "cJSON.h"
#include <stdio.h>
#include "raylib.h"
#include "raymath.h"
#include <stdbool.h>
#include <stdlib.h>

#define GRID_COLS 20
#define GRID_ROWS 20
#define CELL_SIZE 2.5f
#define WALL_HEIGHT 3.0f
#define WALL_THICK 0.25f
#define PLAYER_RADIUS 0.35f
#define PLAYER_SPEED 5.0f
#define MAX_COLLIDERS 512

typedef enum {
    EDGE_NONE = 0,
    EDGE_WALL,
    EDGE_DOOR
} EdgeType;

typedef struct {
    int x, y, w, h;
    Color floorColor;
} Room;

typedef struct {
    BoundingBox box;
} Collider;

static int grid[GRID_ROWS][GRID_COLS] = { 0 };
static EdgeType hEdges[GRID_ROWS + 1][GRID_COLS] = { EDGE_NONE };
static EdgeType vEdges[GRID_ROWS][GRID_COLS + 1] = { EDGE_NONE };

static Collider colliders[MAX_COLLIDERS];
static int colliderCount = 0;

static void AddCollider(BoundingBox box) {
    if (colliderCount < MAX_COLLIDERS) {
        colliders[colliderCount++].box = box;
    }
}

static void CarveRoom(Room r, int id) {
    for (int y = r.y; y < r.y + r.h; y++) {
        for (int x = r.x; x < r.x + r.w; x++) {
            if (x >= 0 && x < GRID_COLS && y >= 0 && y < GRID_ROWS) {
                grid[y][x] = id;
            }
        }
    }
}

static void GenerateEdgesAndDoors(Room rooms[], int roomCount) {
    // 1. Mark all boundaries as potential walls
    for (int y = 0; y <= GRID_ROWS; y++) {
        for (int x = 0; x < GRID_COLS; x++) {
            int top = (y > 0) ? grid[y - 1][x] : 0;
            int bot = (y < GRID_ROWS) ? grid[y][x] : 0;
            if (top != bot) hEdges[y][x] = EDGE_WALL;
        }
    }

    for (int y = 0; y < GRID_ROWS; y++) {
        for (int x = 0; x <= GRID_COLS; x++) {
            int left = (x > 0) ? grid[y][x - 1] : 0;
            int right = (x < GRID_COLS) ? grid[y][x] : 0;
            if (left != right) vEdges[y][x] = EDGE_WALL;
        }
    }

    // 2. Procedurally place one door between each pair of adjacent rooms
    for (int a = 0; a < roomCount; a++) {
        for (int b = a + 1; b < roomCount; b++) {
            int idA = a + 1;
            int idB = b + 1;
            bool doorCreated = false;

            // Search horizontal shared borders
            for (int y = 0; y <= GRID_ROWS && !doorCreated; y++) {
                for (int x = 0; x < GRID_COLS && !doorCreated; x++) {
                    int top = (y > 0) ? grid[y - 1][x] : 0;
                    int bot = (y < GRID_ROWS) ? grid[y][x] : 0;
                    if ((top == idA && bot == idB) || (top == idB && bot == idA)) {
                        hEdges[y][x] = EDGE_DOOR;
                        doorCreated = true;
                    }
                }
            }

            // Search vertical shared borders if no horizontal door was placed
            for (int y = 0; y < GRID_ROWS && !doorCreated; y++) {
                for (int x = 0; x <= GRID_COLS && !doorCreated; x++) {
                    int left = (x > 0) ? grid[y][x - 1] : 0;
                    int right = (x < GRID_COLS) ? grid[y][x] : 0;
                    if ((left == idA && right == idB) || (left == idB && right == idA)) {
                        vEdges[y][x] = EDGE_DOOR;
                        doorCreated = true;
                    }
                }
            }
        }
    }
}

static void BuildCollisionGeometry(void) {
    colliderCount = 0;

    for (int y = 0; y <= GRID_ROWS; y++) {
        for (int x = 0; x < GRID_COLS; x++) {
            if (hEdges[y][x] == EDGE_WALL) {
                Vector3 min = { x * CELL_SIZE, 0.0f, y * CELL_SIZE - WALL_THICK / 2.0f };
                Vector3 max = { (x + 1) * CELL_SIZE, WALL_HEIGHT, y * CELL_SIZE + WALL_THICK / 2.0f };
                AddCollider((BoundingBox){ min, max });
            }
        }
    }

    for (int y = 0; y < GRID_ROWS; y++) {
        for (int x = 0; x <= GRID_COLS; x++) {
            if (vEdges[y][x] == EDGE_WALL) {
                Vector3 min = { x * CELL_SIZE - WALL_THICK / 2.0f, 0.0f, y * CELL_SIZE };
                Vector3 max = { x * CELL_SIZE + WALL_THICK / 2.0f, WALL_HEIGHT, (y + 1) * CELL_SIZE };
                AddCollider((BoundingBox){ min, max });
            }
        }
    }
}

static bool CheckPlayerWallCollision(Vector3 pos) {
    BoundingBox playerBox = {
        (Vector3){ pos.x - PLAYER_RADIUS, 0.0f, pos.z - PLAYER_RADIUS },
        (Vector3){ pos.x + PLAYER_RADIUS, 1.8f, pos.z + PLAYER_RADIUS }
    };

    for (int i = 0; i < colliderCount; i++) {
        if (CheckCollisionBoxes(playerBox, colliders[i].box)) {
            return true;
        }
    }
    return false;
}

static Vector3 MoveWithSliding(Vector3 current, Vector3 delta) {
    // Resolve X axis
    Vector3 stepX = current;
    stepX.x += delta.x;
    if (!CheckPlayerWallCollision(stepX)) {
        current.x = stepX.x;
    }

    // Resolve Z axis
    Vector3 stepZ = current;
    stepZ.z += delta.z;
    if (!CheckPlayerWallCollision(stepZ)) {
        current.z = stepZ.z;
    }

    return current;
}

char *test_cJSON(void) {
    const unsigned int resolution_numbers[3][2] = {
        {1280, 720},
        {1920, 1080},
        {3840, 2160}
    };
    char *string = NULL;
    cJSON *name = NULL;
    cJSON *resolutions = NULL;
    cJSON *resolution = NULL;
    cJSON *width = NULL;
    cJSON *height = NULL;
    size_t index = 0;

    cJSON *monitor = cJSON_CreateObject();
    if (monitor == NULL)
    {
        goto end;
    }

    name = cJSON_CreateString("Awesome 4K");
    if (name == NULL)
    {
        goto end;
    }
    /* after creation was successful, immediately add it to the monitor,
     * thereby transferring ownership of the pointer to it */
    cJSON_AddItemToObject(monitor, "name", name);

    resolutions = cJSON_CreateArray();
    if (resolutions == NULL)
    {
        goto end;
    }
    cJSON_AddItemToObject(monitor, "resolutions", resolutions);

    for (index = 0; index < (sizeof(resolution_numbers) / (2 * sizeof(int))); ++index)
    {
        resolution = cJSON_CreateObject();
        if (resolution == NULL)
        {
            goto end;
        }
        cJSON_AddItemToArray(resolutions, resolution);

        width = cJSON_CreateNumber(resolution_numbers[index][0]);
        if (width == NULL)
        {
            goto end;
        }
        cJSON_AddItemToObject(resolution, "width", width);

        height = cJSON_CreateNumber(resolution_numbers[index][1]);
        if (height == NULL)
        {
            goto end;
        }
        cJSON_AddItemToObject(resolution, "height", height);
    }

    string = cJSON_Print(monitor);
    if (string == NULL)
    {
        fprintf(stderr, "Failed to print monitor.\n");
    }

end:
    cJSON_Delete(monitor);
    return string;
}

int main(void) {
    const int screenWidth = 1280;
    const int screenHeight = 720;
    InitWindow(screenWidth, screenHeight, "Overhead Perspective - Multi-Room Layout");
    SetTargetFPS(60);

    // Define room layouts with varying dimensions
    Room rooms[] = {
        { 2, 2, 3, 2, (Color){ 195, 160, 130, 255 } }, // 3x2 Living area
        { 5, 2, 2, 2, (Color){ 175, 145, 120, 255 } }, // 2x2 Kitchenette
        { 2, 4, 5, 3, (Color){ 205, 175, 145, 255 } }, // 5x3 Main hall
        { 7, 3, 4, 4, (Color){ 185, 155, 125, 255 } }  // 4x4 Master bedroom
    };
    int roomCount = sizeof(rooms) / sizeof(rooms[0]);

    for (int i = 0; i < roomCount; i++) {
        CarveRoom(rooms[i], i + 1);
    }

    GenerateEdgesAndDoors(rooms, roomCount);
    BuildCollisionGeometry();

    Vector3 playerPos = { 3.5f * CELL_SIZE, 0.0f, 3.0f * CELL_SIZE };

    // Twelve Minutes camera setup: Perspective, overhead, high elevation
    Camera3D camera = { 0 };
    camera.position = (Vector3){ playerPos.x, 15.5f, playerPos.z };
    camera.target = playerPos;
    camera.up = (Vector3){ 0.0f, 0.0f, -1.0f }; // Screen 'up' matches -Z
    camera.fovy = 46.0f;
    camera.projection = CAMERA_PERSPECTIVE;

    Color wallColor = (Color){ 42, 48, 60, 255 };
    Color wallTopColor = (Color){ 70, 80, 95, 255 };
    Color lintelColor = (Color){ 80, 90, 105, 255 };

    while (!WindowShouldClose()) {
        float dt = GetFrameTime();

        // 1. Input handling
        Vector3 moveInput = { 0 };
        if (IsKeyDown(KEY_W)) moveInput.z -= 1.0f;
        if (IsKeyDown(KEY_S)) moveInput.z += 1.0f;
        if (IsKeyDown(KEY_A)) moveInput.x -= 1.0f;
        if (IsKeyDown(KEY_D)) moveInput.x += 1.0f;

        if (Vector3Length(moveInput) > 0.0f) {
            moveInput = Vector3Normalize(moveInput);
            Vector3 delta = Vector3Scale(moveInput, PLAYER_SPEED * dt);
            playerPos = MoveWithSliding(playerPos, delta);
        }

        // 2. Camera tracking
        camera.target = Vector3Lerp(camera.target, playerPos, 8.0f * dt);
        camera.position = (Vector3){ camera.target.x, 15.5f, camera.target.z };

        // 3. Rendering
        BeginDrawing();
        ClearBackground((Color){ 15, 17, 22, 255 });

        BeginMode3D(camera);

        // Floors
        for (int y = 0; y < GRID_ROWS; y++) {
            for (int x = 0; x < GRID_COLS; x++) {
                int id = grid[y][x];
                if (id > 0) {
                    Vector3 floorPos = { (x + 0.5f) * CELL_SIZE, -0.05f, (y + 0.5f) * CELL_SIZE };
                    DrawCube(floorPos, CELL_SIZE, 0.1f, CELL_SIZE, rooms[id - 1].floorColor);
                    DrawCubeWires(floorPos, CELL_SIZE, 0.1f, CELL_SIZE, (Color){ 0, 0, 0, 30 });
                }
            }
        }

        // Horizontal walls and door lintels
        for (int y = 0; y <= GRID_ROWS; y++) {
            for (int x = 0; x < GRID_COLS; x++) {
                Vector3 center = { (x + 0.5f) * CELL_SIZE, WALL_HEIGHT / 2.0f, y * CELL_SIZE };
                if (hEdges[y][x] == EDGE_WALL) {
                    DrawCube(center, CELL_SIZE, WALL_HEIGHT, WALL_THICK, wallColor);
                    DrawCubeWires(center, CELL_SIZE, WALL_HEIGHT, WALL_THICK, wallTopColor);
                } else if (hEdges[y][x] == EDGE_DOOR) {
                    // Elevated lintel allowing clearance underneath
                    Vector3 lintelCenter = { center.x, WALL_HEIGHT - 0.35f, center.z };
                    DrawCube(lintelCenter, CELL_SIZE, 0.7f, WALL_THICK, lintelColor);
                }
            }
        }

        // Vertical walls and door lintels
        for (int y = 0; y < GRID_ROWS; y++) {
            for (int x = 0; x <= GRID_COLS; x++) {
                Vector3 center = { x * CELL_SIZE, WALL_HEIGHT / 2.0f, (y + 0.5f) * CELL_SIZE };
                if (vEdges[y][x] == EDGE_WALL) {
                    DrawCube(center, WALL_THICK, WALL_HEIGHT, CELL_SIZE, wallColor);
                    DrawCubeWires(center, WALL_THICK, WALL_HEIGHT, CELL_SIZE, wallTopColor);
                } else if (vEdges[y][x] == EDGE_DOOR) {
                    // Elevated lintel allowing clearance underneath
                    Vector3 lintelCenter = { center.x, WALL_HEIGHT - 0.35f, center.z };
                    DrawCube(lintelCenter, WALL_THICK, 0.7f, CELL_SIZE, lintelColor);
                }
            }
        }

        // Player marker (capsule-like representation with facing orientation)
        Vector3 bodyPos = { playerPos.x, 0.75f, playerPos.z };
        Vector3 headPos = { playerPos.x, 1.45f, playerPos.z };
        DrawCylinder(bodyPos, PLAYER_RADIUS, PLAYER_RADIUS * 0.85f, 1.2f, 16, (Color){ 210, 60, 60, 255 });
        DrawSphere(headPos, PLAYER_RADIUS * 0.75f, (Color){ 240, 200, 160, 255 });

        EndMode3D();

        DrawText("WASD: Move between rooms", 20, 20, 18, RAYWHITE);
        DrawFPS(screenWidth - 90, 20);

        EndDrawing();
    }

    CloseWindow();
    char *monitor = test_cJSON();
    printf(monitor);
    return 0;
}
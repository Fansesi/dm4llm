#include "raylib.h"

#include "world.h"
#include "actor.h"

/* Single definitions of the world state declared in world.h */
int grid[GRID_ROWS][GRID_COLS] = { 0 };
EdgeType hEdges[GRID_ROWS + 1][GRID_COLS] = { EDGE_NONE };
EdgeType vEdges[GRID_ROWS][GRID_COLS + 1] = { EDGE_NONE };

Collider colliders[MAX_COLLIDERS];
int colliderCount = 0;

void AddCollider(BoundingBox box) {
    if (colliderCount < MAX_COLLIDERS) {
        colliders[colliderCount++].box = box;
    }
}

void CarveRoom(Room r, int id) {
    for (int y = r.y; y < r.y + r.h; y++) {
        for (int x = r.x; x < r.x + r.w; x++) {
            if (x >= 0 && x < GRID_COLS && y >= 0 && y < GRID_ROWS) {
                grid[y][x] = id;
            }
        }
    }
}

void GenerateWalls(void) {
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
}

typedef struct {
    int axis; /* 0 = horizontal edge (hEdges), 1 = vertical edge (vEdges) */
    int row;
    int col;
    int room; /* 1-based room id */
} DoorClaim;

static bool CellIsRoom(int x, int y) {
    return x >= 0 && x < GRID_COLS && y >= 0 && y < GRID_ROWS &&
           grid[y][x] != 0;
}

static void AddClaim(DoorClaim *claims, int *count, int axis, int row, int col,
                     int room) {
    if (*count >= MAX_ROOMS * 4) return;
    claims[*count].axis = axis;
    claims[*count].row = row;
    claims[*count].col = col;
    claims[*count].room = room;
    (*count)++;
}

/* Turn the hand-drawn door distances into EDGE_DOOR openings. An opening is
   only punched where two different rooms claim the *same* edge cell, so a
   mismatched pair (crew_bunks/radio_comms) stays a wall. */
void AddDoors(Room rooms[], int roomCount) {
    DoorClaim claims[MAX_ROOMS * 4];
    int claimCount = 0;

    for (int i = 0; i < roomCount; i++) {
        Room *r = &rooms[i];
        int id = i + 1;

        int top = r->doors[1]; /* hEdges[r->y][r->x + d] */
        if (top >= 0) {
            int col = r->x + top;
            if (col >= 0 && col < GRID_COLS && r->y >= 0 &&
                CellIsRoom(col, r->y - 1) && CellIsRoom(col, r->y)) {
                AddClaim(claims, &claimCount, 0, r->y, col, id);
            }
        }

        int bottom = r->doors[3]; /* hEdges[r->y+r->h][r->x+r->w-1-d] */
        if (bottom >= 0) {
            int col = r->x + r->w - 1 - bottom;
            int row = r->y + r->h;
            if (col >= 0 && col < GRID_COLS && row > 0 && row <= GRID_ROWS &&
                CellIsRoom(col, row - 1) && CellIsRoom(col, row)) {
                AddClaim(claims, &claimCount, 0, row, col, id);
            }
        }

        int left = r->doors[0]; /* vEdges[r->y+r->h-1-d][r->x] */
        if (left >= 0) {
            int row = r->y + r->h - 1 - left;
            int col = r->x;
            if (row >= 0 && row < GRID_ROWS && col > 0 && col <= GRID_COLS &&
                CellIsRoom(col - 1, row) && CellIsRoom(col, row)) {
                AddClaim(claims, &claimCount, 1, row, col, id);
            }
        }

        int right = r->doors[2]; /* vEdges[r->y+d][r->x+r->w] */
        if (right >= 0) {
            int row = r->y + right;
            int col = r->x + r->w;
            if (row >= 0 && row < GRID_ROWS && col > 0 && col <= GRID_COLS &&
                CellIsRoom(col - 1, row) && CellIsRoom(col, row)) {
                AddClaim(claims, &claimCount, 1, row, col, id);
            }
        }
    }

    for (int a = 0; a < claimCount; a++) {
        for (int b = a + 1; b < claimCount; b++) {
            if (claims[a].axis == claims[b].axis &&
                claims[a].row == claims[b].row &&
                claims[a].col == claims[b].col &&
                claims[a].room != claims[b].room) {
                if (claims[a].axis == 0) {
                    hEdges[claims[a].row][claims[a].col] = EDGE_DOOR;
                } else {
                    vEdges[claims[a].row][claims[a].col] = EDGE_DOOR;
                }
            }
        }
    }
}

void BuildCollisionGeometry(void) {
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

bool CheckPlayerWallCollision(Vector3 pos) {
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
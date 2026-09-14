/*
 * Repro: room labels drawn as projected screen-space text.
 *
 * Build & run (from the project root):
 *   cc -Isrc/app/include -std=c99 -Wall -Wextra \
 *      src/app/test/label_projected_repro.c -o bin/label_projected_repro \
 *      -lraylib -lGL -lm -lpthread -ldl -lrt -lX11
 *   ./bin/label_projected_repro
 *
 * Writes ./label_projected.png. Each room rect is outlined (red) so the label
 * can be checked against its footprint; portrait rooms rotate 90 degrees so
 * the text reads along the long axis.
 */

#include "raylib.h"
#include "raymath.h"
#include <math.h>
#include <stdbool.h>
#include <stdio.h>

#define CELL 2.0f

typedef struct {
    int x, y, w, h;
    const char *name;
} RoomRect;

static const RoomRect ROOMS[] = {
    { 4, 6, 7, 4, "Central Hub Room" },
    { 4, 10, 3, 4, "Meteorology Lab Room" },
    { 8, 10, 4, 3, "Infirmary Room" },
};
#define ROOM_COUNT ((int)(sizeof(ROOMS) / sizeof(ROOMS[0])))

static void DrawScreenRoomLabels(Camera3D cam) {
    Font font = GetFontDefault();
    const Color color = (Color){ 70, 80, 95, 255 };

    for (int i = 0; i < ROOM_COUNT; i++) {
        RoomRect r = ROOMS[i];

        Vector2 p0 = GetWorldToScreen(
            (Vector3){ r.x * CELL, 0.0f, r.y * CELL }, cam);
        Vector2 p1 = GetWorldToScreen(
            (Vector3){ (r.x + r.w) * CELL, 0.0f, (r.y + r.h) * CELL }, cam);

        float pw = fabsf(p1.x - p0.x);
        float ph = fabsf(p1.y - p0.y);
        float longPx = fmaxf(pw, ph);
        float shortPx = fminf(pw, ph);

        int ref = 20;
        float refW = MeasureTextEx(font, r.name, (float)ref, 1.0f).x;
        if (refW <= 0.0f) continue;

        float fontPx = (float)ref * (longPx * 0.85f / refW);
        float cap = shortPx * 0.5f;
        if (fontPx > cap) fontPx = cap;
        if (fontPx < 6.0f) continue;

        Vector2 centre = { (p0.x + p1.x) / 2.0f, (p0.y + p1.y) / 2.0f };
        Vector2 size = MeasureTextEx(font, r.name, fontPx, 1.0f);
        float rotation = (ph > pw) ? 90.0f : 0.0f;

        printf("%-24s p0=(%.1f,%.1f) p1=(%.1f,%.1f) pw=%.1f ph=%.1f "
               "refW=%.1f fontPx=%.2f size=(%.1f,%.1f) rot=%.0f\n",
               r.name, p0.x, p0.y, p1.x, p1.y, pw, ph, refW, fontPx,
               size.x, size.y, rotation);
        fflush(stdout);

        DrawTextPro(font, r.name, centre,
                    (Vector2){ size.x / 2.0f, size.y / 2.0f }, rotation, fontPx,
                    1.0f, color);
    }
}

int main(void) {
    InitWindow(1000, 700, "label repro");
    SetTargetFPS(60);

    Camera3D cam = { 0 };
    cam.position = (Vector3){ 20.0f, 22.0f, 20.0f };
    cam.target = (Vector3){ 20.0f, 0.0f, 20.0f };
    cam.up = (Vector3){ 0.0f, 0.0f, -1.0f };
    cam.fovy = 60.0f;
    cam.projection = CAMERA_PERSPECTIVE;

    for (int frame = 0; frame < 90; frame++) {
        BeginDrawing();
        ClearBackground((Color){ 15, 17, 22, 255 });

        BeginMode3D(cam);

        for (int y = 0; y < 18; y++) {
            for (int x = 0; x < 20; x++) {
                DrawCube((Vector3){ (x + 0.5f) * CELL, -0.05f, (y + 0.5f) * CELL },
                         CELL, 0.1f, CELL, (Color){ 240, 240, 240, 255 });
            }
        }

        for (int i = 0; i < ROOM_COUNT; i++) {
            RoomRect r = ROOMS[i];
            DrawCubeWires((Vector3){ (r.x + r.w / 2.0f) * CELL, 0.01f,
                                     (r.y + r.h / 2.0f) * CELL },
                          r.w * CELL, 0.02f, r.h * CELL,
                          (Color){ 200, 80, 80, 255 });
        }

        EndMode3D();

        DrawScreenRoomLabels(cam);

        DrawText("projected screen-space labels", 16, 12, 20, RAYWHITE);
        DrawFPS(920, 12);

        EndDrawing();

        if (frame == 60) {
            TakeScreenshot("label_projected.png");
            printf("wrote label_projected.png\n");
            fflush(stdout);
        }
    }

    CloseWindow();
    return 0;
}

package com.ayaanyx7.sa1;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.View;

import org.libsdl.app.SDLActivity;

import java.util.HashSet;
import java.util.Set;

/** On-screen pad, sent as the engine's default keyboard bindings. */
public class TouchControls extends View {
    private static final String[] NAMES = { "A", "B", "X", "Y", "L", "R", "START" };
    private static final int[] KEYS = {
        KeyEvent.KEYCODE_Z, KeyEvent.KEYCODE_X, KeyEvent.KEYCODE_A, KeyEvent.KEYCODE_S,
        KeyEvent.KEYCODE_Q, KeyEvent.KEYCODE_W, KeyEvent.KEYCODE_ENTER };

    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final float[][] spots = new float[7][3];
    private final float dp;
    private float padX, padY, padR;
    private Set<Integer> held = new HashSet<>();

    public TouchControls(Context c) {
        super(c);
        dp = c.getResources().getDisplayMetrics().density;
    }

    private void spot(int i, float x, float y, float r) {
        spots[i][0] = x;
        spots[i][1] = y;
        spots[i][2] = r;
    }

    @Override
    protected void onSizeChanged(int w, int h, int oldW, int oldH) {
        padR = 72 * dp;
        padX = 110 * dp;
        padY = h - 100 * dp;
        float x = w - 110 * dp, y = h - 100 * dp, r = 30 * dp, d = 54 * dp;
        spot(0, x, y + d, r);
        spot(1, x + d, y, r);
        spot(2, x - d, y, r);
        spot(3, x, y - d, r);
        spot(4, 60 * dp, 50 * dp, r);
        spot(5, w - 60 * dp, 50 * dp, r);
        spot(6, w / 2f, h - 36 * dp, 26 * dp);
    }

    @Override
    protected void onDraw(Canvas c) {
        paint.setColor(0x44ffffff);
        c.drawCircle(padX, padY, padR, paint);
        for (int i = 0; i < spots.length; i++) {
            paint.setColor(held.contains(KEYS[i]) ? 0x99ffffff : 0x44ffffff);
            c.drawCircle(spots[i][0], spots[i][1], spots[i][2], paint);
            paint.setColor(0xccffffff);
            paint.setTextAlign(Paint.Align.CENTER);
            paint.setTextSize((i == 6 ? 12 : 20) * dp);
            c.drawText(NAMES[i], spots[i][0], spots[i][1] + paint.getTextSize() / 3, paint);
        }
    }

    @Override
    public boolean onTouchEvent(MotionEvent e) {
        Set<Integer> now = new HashSet<>();
        int action = e.getActionMasked();
        if (action != MotionEvent.ACTION_UP && action != MotionEvent.ACTION_CANCEL) {
            for (int p = 0; p < e.getPointerCount(); p++) {
                if (action == MotionEvent.ACTION_POINTER_UP && p == e.getActionIndex()) continue;
                float x = e.getX(p), y = e.getY(p);
                float dx = x - padX, dy = y - padY;
                double far = Math.hypot(dx, dy);
                if (far < padR * 1.5f && far > padR * 0.2f) {
                    if (dx < -far * 0.38) now.add(KeyEvent.KEYCODE_DPAD_LEFT);
                    if (dx > far * 0.38) now.add(KeyEvent.KEYCODE_DPAD_RIGHT);
                    if (dy < -far * 0.38) now.add(KeyEvent.KEYCODE_DPAD_UP);
                    if (dy > far * 0.38) now.add(KeyEvent.KEYCODE_DPAD_DOWN);
                }
                for (int i = 0; i < spots.length; i++) {
                    if (Math.hypot(x - spots[i][0], y - spots[i][1]) < spots[i][2] * 1.2f) {
                        now.add(KEYS[i]);
                    }
                }
            }
        }
        press(now);
        return true;
    }

    private void press(Set<Integer> now) {
        for (int k : held) if (!now.contains(k)) SDLActivity.onNativeKeyUp(k);
        for (int k : now) if (!held.contains(k)) SDLActivity.onNativeKeyDown(k);
        held = now;
        invalidate();
    }

    @Override
    public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (!focused) press(new HashSet<>());
    }
}

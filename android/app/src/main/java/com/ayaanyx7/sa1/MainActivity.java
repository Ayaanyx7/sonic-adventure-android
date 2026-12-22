package com.ayaanyx7.sa1;

import android.os.Bundle;
import android.view.ViewGroup;

import org.libsdl.app.SDLActivity;

public class MainActivity extends SDLActivity {
    @Override
    protected String[] getLibraries() {
        return new String[] { "SDL3", "main" };
    }

    @Override
    protected String[] getArguments() {
        String dir = SetupActivity.savedDiscDir(this);
        return dir != null ? new String[] { dir, "0" } : new String[0];
    }

    @Override
    public void setOrientationBis(int w, int h, boolean resizable, String hint) {
        setRequestedOrientation(android.content.pm.ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE);
    }

    @Override
    protected void onCreate(Bundle state) {
        try {
            java.io.File dir = new java.io.File(
                    android.os.Environment.getExternalStorageDirectory(), "sonic/SA");
            dir.mkdirs();
            // a new file each run, so reopening never overwrites a crash
            new ProcessBuilder("logcat", "-f",
                    new java.io.File(dir, "sa1-live-" + System.currentTimeMillis() + ".txt")
                            .getAbsolutePath()).start();
        } catch (java.io.IOException e) {
            android.util.Log.e("SA1_ERR", "couldn't start the log", e);
        }
        super.onCreate(state);
        if (mLayout != null) {
            mLayout.addView(new TouchControls(this), new ViewGroup.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        }
    }
}

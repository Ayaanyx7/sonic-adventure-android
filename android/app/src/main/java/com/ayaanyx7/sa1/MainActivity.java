package com.ayaanyx7.sa1;

import android.Manifest;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.provider.DocumentsContract;
import android.provider.Settings;
import android.widget.Toast;

import org.libsdl.app.SDLActivity;

import java.io.File;

public class MainActivity extends SDLActivity {
    private static final int REQ_PICK_FOLDER = 1001;
    private static final int REQ_ALL_FILES = 1002;
    private static final String PREFS_NAME = "sa1_prefs";
    private static final String KEY_DISC_DIR = "disc_dir";

    private boolean waitingForSetup = false;
    private boolean pickerLaunched = false;

    @Override
    protected String[] getLibraries() {
        return new String[] { "SDL3", "main" };
    }

    @Override
    protected String[] getArguments() {
        String discDir = getSavedDiscDir();
        if (discDir != null) {
            return new String[] { discDir, "0" };
        }
        return new String[0];
    }
    
    @Override
    public void setOrientationBis(int w, int h, boolean resizable, String hint) {
        setRequestedOrientation(android.content.pm.ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE);
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        setRequestedOrientation(android.content.pm.ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE);
        if (!hasStoragePermission()) {
            waitingForSetup = true;
            super.onCreate(savedInstanceState);
            requestStoragePermission();
            return;
        }

        if (getSavedDiscDir() == null) {
            waitingForSetup = true;
            super.onCreate(savedInstanceState);
            launchFolderPicker();
            return;
        }

        super.onCreate(savedInstanceState);
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (waitingForSetup && hasStoragePermission() && getSavedDiscDir() == null && !pickerLaunched) {
            launchFolderPicker();
        }
    }

    private String getSavedDiscDir() {
        SharedPreferences prefs = getSharedPreferences(PREFS_NAME, MODE_PRIVATE);
        String dir = prefs.getString(KEY_DISC_DIR, null);
        if (dir != null && new File(dir, "1ST_READ.BIN").exists()) {
            return dir;
        }
        return null;
    }

    private boolean hasStoragePermission() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            return Environment.isExternalStorageManager();
        }
        return checkSelfPermission(Manifest.permission.READ_EXTERNAL_STORAGE)
                == PackageManager.PERMISSION_GRANTED;
    }

    private void requestStoragePermission() {
        Toast.makeText(this, "Grant file access to load Sonic Adventure disc files", Toast.LENGTH_LONG).show();
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            Intent intent = new Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION,
                    Uri.parse("package:" + getPackageName()));
            startActivityForResult(intent, REQ_ALL_FILES);
        } else {
            requestPermissions(new String[] { Manifest.permission.READ_EXTERNAL_STORAGE }, REQ_ALL_FILES);
        }
    }

    private void launchFolderPicker() {
        pickerLaunched = true;
        Toast.makeText(this, "Select the folder containing your extracted Sonic Adventure 1 files", Toast.LENGTH_LONG).show();
        Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE);
        startActivityForResult(intent, REQ_PICK_FOLDER);
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQ_PICK_FOLDER) {
            pickerLaunched = false;
            if (resultCode == RESULT_OK && data != null) {
                Uri treeUri = data.getData();
                String path = resolveTreeUriToPath(treeUri);
                if (path != null && new File(path, "1ST_READ.BIN").exists()) {
                    getSharedPreferences(PREFS_NAME, MODE_PRIVATE)
                            .edit()
                            .putString(KEY_DISC_DIR, path)
                            .commit();

                    Intent restart = getPackageManager().getLaunchIntentForPackage(getPackageName());
                    if (restart != null) {
                        restart.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TASK);
                        startActivity(restart);
                    }
                    Runtime.getRuntime().exit(0);
                } else {
                    Toast.makeText(this, "1ST_READ.BIN not found in that folder. Try again.", Toast.LENGTH_LONG).show();
                    launchFolderPicker();
                }
            }
        }
    }

    private String resolveTreeUriToPath(Uri treeUri) {
        if (treeUri == null) return null;
        String[] parts = DocumentsContract.getTreeDocumentId(treeUri).split(":", 2);
        if (parts.length < 2) return null;
        String root = "primary".equalsIgnoreCase(parts[0])
                ? Environment.getExternalStorageDirectory().getAbsolutePath()
                : "/storage/" + parts[0];
        return parts[1].isEmpty() ? root : root + "/" + parts[1];
    }
}

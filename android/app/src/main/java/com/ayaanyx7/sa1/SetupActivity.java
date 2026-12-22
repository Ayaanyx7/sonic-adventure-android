package com.ayaanyx7.sa1;

import android.Manifest;
import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.provider.DocumentsContract;
import android.provider.Settings;
import android.view.Gravity;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.io.File;

/** Gets permission and the disc folder before any native code loads. */
public class SetupActivity extends Activity {
    private static final int PICK = 1001;
    private TextView message;
    private Button button;

    static String savedDiscDir(Context c) {
        String dir = c.getSharedPreferences("sa1_prefs", MODE_PRIVATE).getString("disc_dir", null);
        return dir != null && new File(dir, "1ST_READ.BIN").exists() ? dir : null;
    }

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER);
        message = new TextView(this);
        message.setGravity(Gravity.CENTER);
        button = new Button(this);
        box.addView(message);
        box.addView(button, new LinearLayout.LayoutParams(-2, -2));
        setContentView(box);
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (!allowed()) {
            message.setText("The game needs file access to read the disc files.");
            button.setText("Grant access");
            button.setOnClickListener(v -> askAccess());
        } else if (savedDiscDir(this) != null) {
            saveLog();
            saveExitReasons();
            startActivity(new Intent(this, MainActivity.class));
            finish();
        } else {
            if (message.length() == 0 || "Grant access".contentEquals(button.getText())) {
                message.setText("Choose the folder that contains 1ST_READ.BIN.");
            }
            button.setText("Choose folder");
            button.setOnClickListener(v ->
                    startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE), PICK));
        }
    }

    /** Saves what the last run logged, including a crash, for bug reports. */
    private void saveLog() {
        try {
            File dir = new File(Environment.getExternalStorageDirectory(), "sonic/SA");
            dir.mkdirs();
            File out = new File(dir, "sa1-log.txt");
            out.delete();
            new ProcessBuilder("logcat", "-d", "-f", out.getAbsolutePath()).start().waitFor();
        } catch (Exception e) {
            android.util.Log.e("SA1_ERR", "couldn't save the log", e);
        }
    }

    /** Writes Android's record of why the app last closed. */
    private void saveExitReasons() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) return;
        File dir = new File(Environment.getExternalStorageDirectory(), "sonic/SA");
        try (java.io.PrintWriter out = new java.io.PrintWriter(new File(dir, "sa1-exit.txt"))) {
            android.app.ActivityManager am = getSystemService(android.app.ActivityManager.class);
            for (android.app.ApplicationExitInfo info :
                    am.getHistoricalProcessExitReasons(null, 0, 5)) {
                out.println(info);
                try (java.io.InputStream in = info.getTraceInputStream()) {
                    if (in == null) continue;
                    // binary on native crashes, so encode it as text
                    java.io.ByteArrayOutputStream bytes = new java.io.ByteArrayOutputStream();
                    byte[] buf = new byte[8192];
                    for (int n; (n = in.read(buf)) > 0; ) bytes.write(buf, 0, n);
                    out.println("TRACE " + android.util.Base64.encodeToString(
                            bytes.toByteArray(), android.util.Base64.DEFAULT));
                }
            }
        } catch (Exception e) {
            android.util.Log.e("SA1_ERR", "couldn't save exit reasons", e);
        }
    }

    private boolean allowed() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            return Environment.isExternalStorageManager();
        }
        return checkSelfPermission(Manifest.permission.READ_EXTERNAL_STORAGE)
                == PackageManager.PERMISSION_GRANTED;
    }

    private void askAccess() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            startActivity(new Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION,
                    Uri.parse("package:" + getPackageName())));
        } else {
            requestPermissions(new String[] { Manifest.permission.READ_EXTERNAL_STORAGE }, 1);
        }
    }

    @Override
    protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request != PICK || result != RESULT_OK || data == null) return;
        try {
            String[] parts = DocumentsContract.getTreeDocumentId(data.getData()).split(":", 2);
            String root = "primary".equalsIgnoreCase(parts[0])
                    ? Environment.getExternalStorageDirectory().getAbsolutePath()
                    : "/storage/" + parts[0];
            String path = parts[1].isEmpty() ? root : root + "/" + parts[1];
            if (new File(path, "1ST_READ.BIN").exists()) {
                getSharedPreferences("sa1_prefs", MODE_PRIVATE).edit()
                        .putString("disc_dir", path).commit();
            } else {
                message.setText("Can't read 1ST_READ.BIN in " + path);
            }
        } catch (Exception e) {
            message.setText("Couldn't use that folder: " + e);
        }
    }
}

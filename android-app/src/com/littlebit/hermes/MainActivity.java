package com.littlebit.hermes;

import android.app.Activity;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.Gravity;
import android.view.View;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.security.MessageDigest;

/**
 * The whole Android app: fetch the model once, run the bundled llama-server
 * from nativeLibraryDir, then show llama-server's own web UI in a WebView.
 * No Python, no console server, no network after the download.
 */
public class MainActivity extends Activity {
    // The trained support-triage arm (v0.1.3 asset) — a standalone Qwen3-0.6B
    // fine-tune, the same 378 MiB class as the base model, not an extra file.
    // The gate in assets/chat.html is written for this pack.
    private static final String MODEL_URL =
            "https://github.com/hunterlaidlawwork/littlebit-hermes/releases/download/v0.1.3/fast-local-customer-suppor-qwen3-06b-q4_k_m.gguf";
    private static final String MODEL_SHA =
            "6033c7db7b65e60dc2fdbcd781aa757514078beb7c202d806cda60a93049619a";
    private static final String MODEL_NAME = "fast-local-customer-suppor-qwen3-06b-q4_k_m.gguf";
    private static final String HOST = "127.0.0.1";
    private static final int PORT = 8080;

    private final Handler ui = new Handler(Looper.getMainLooper());
    private TextView status;
    private ProgressBar bar;
    private WebView webView;
    private Process server;
    private File modelFile;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setGravity(Gravity.CENTER);
        root.setPadding(48, 48, 48, 48);

        status = new TextView(this);
        status.setTextSize(16);
        status.setGravity(Gravity.CENTER);
        status.setOnClickListener(v -> retry());
        bar = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        bar.setMax(100);
        root.addView(status, new LinearLayout.LayoutParams(-1, -2));
        root.addView(bar, new LinearLayout.LayoutParams(-1, 24));
        setContentView(root);

        modelFile = new File(new File(getFilesDir(), "models"), MODEL_NAME);
        setStatus("Preparing " + MODEL_NAME + "\u2026");
        startPrepare();
    }

    private void retry() {
        setStatus("Retrying\u2026");
        startPrepare();
    }

    private void startPrepare() {
        new Thread(() -> {
            try {
                prepare();
            } catch (Throwable t) {
                final String msg = "Error: " + t.getMessage();
                ui.post(() -> setStatus(msg + "\n(tap to retry)"));
            }
        }, "littlebit-prepare").start();
    }

    private void setStatus(String s) {
        ui.post(() -> {
            if (status != null) status.setText(s);
        });
    }

    private void setBarProgress(int p) {
        ui.post(() -> {
            if (bar != null) bar.setProgress(p);
        });
    }

    private void prepare() throws Exception {
        File dir = modelFile.getParentFile();
        if (!dir.isDirectory() && !dir.mkdirs()) {
            throw new IOException("cannot create " + dir);
        }
        if (!modelFile.isFile() || modelFile.length() == 0
                || !MODEL_SHA.equals(sha256(modelFile))) {
            for (int attempt = 1; ; attempt++) {
                try {
                    downloadModel(dir);
                    break;
                } catch (IOException e) {
                    if (attempt >= 4) throw e;
                    setStatus("Connection dropped (" + e.getMessage() + ") \u2014 auto-retry " + attempt + " of 3\u2026");
                    Thread.sleep(2000L * attempt);
                }
            }
        }
        if (isHealthy()) {
            ui.post(this::showWebView);
            return;
        }
        startServer();
        waitHealthy();
        ui.post(this::showWebView);
    }

    /** True if something already answers /health on our port (e.g., from a previous launch). */
    private boolean isHealthy() {
        HttpURLConnection hc = null;
        try {
            hc = (HttpURLConnection) new URL("http://" + HOST + ":" + PORT + "/health").openConnection();
            hc.setConnectTimeout(800);
            hc.setReadTimeout(800);
            return hc.getResponseCode() == 200;
        } catch (IOException e) {
            return false;
        } finally {
            if (hc != null) hc.disconnect();
        }
    }

    /** Download with manual redirect following, Range resume, SHA-256 checked before the rename. */
    private void downloadModel(File dir) throws Exception {
        File part = new File(dir, MODEL_NAME + ".part");
        long have = part.isFile() ? part.length() : 0;
        // A resumed attempt: hash what is already on disk so the digest covers the whole file.
        MessageDigest digest = MessageDigest.getInstance("SHA-256");
        if (have > 0) {
            try (InputStream old = new FileInputStream(part)) {
                byte[] b = new byte[64 * 1024];
                int n;
                while ((n = old.read(b)) > 0) digest.update(b, 0, n);
            }
        }
        URL url = new URL(MODEL_URL);
        HttpURLConnection conn = null;
        int code = 0;
        for (int hop = 0; hop < 6; hop++) {
            conn = (HttpURLConnection) url.openConnection();
            conn.setInstanceFollowRedirects(false);
            conn.setConnectTimeout(20000);
            conn.setReadTimeout(30000);
            if (have > 0) conn.setRequestProperty("Range", "bytes=" + have + "-");
            code = conn.getResponseCode();
            if (code == 301 || code == 302 || code == 303 || code == 307 || code == 308) {
                String loc = conn.getHeaderField("Location");
                conn.disconnect();
                if (loc == null) throw new IOException("redirect without Location");
                url = new URL(url, loc);
                continue;
            }
            if (code == 416 && have > 0) {   // stale or oversized .part: start over
                conn.disconnect();
                part.delete();
                have = 0;
                digest = MessageDigest.getInstance("SHA-256");
                url = new URL(MODEL_URL);
                hop = -1;
                continue;
            }
            if (code != 200 && code != 206) throw new IOException("HTTP " + code + " for " + url);
            break;
        }
        if (conn == null) throw new IOException("too many redirects");
        boolean resumed = have > 0 && code == 206;
        if (!resumed) {   // the server ignored Range, or this is a fresh download
            have = 0;
            digest = MessageDigest.getInstance("SHA-256");
        }
        long len = conn.getContentLengthLong();
        long total = len > 0 ? len + have : 396705472L; // published size of this file
        if (have > 0) setBarProgress((int) Math.min(100, have * 100 / total));
        setStatus("Downloading " + MODEL_NAME + (have > 0 ? " (resuming at " + (have * 100 / total) + "%)" : "") + "\u2026");
        try (InputStream in = conn.getInputStream();
             FileOutputStream out = new FileOutputStream(part, resumed)) {
            byte[] buf = new byte[64 * 1024];
            long done = have;
            int lastPct = -1;
            int n;
            while ((n = in.read(buf)) > 0) {
                out.write(buf, 0, n);
                digest.update(buf, 0, n);
                done += n;
                int pct = (int) (done * 100 / total);
                if (pct != lastPct) {
                    lastPct = pct;
                    setBarProgress(Math.min(100, pct));
                    setStatus("Downloading " + MODEL_NAME + " \u2014 " + pct + "%");
                }
            }
            out.getFD().sync();
        } finally {
            conn.disconnect();
        }
        String got = toHex(digest.digest());
        if (!MODEL_SHA.equals(got)) {
            if (!part.delete()) part.deleteOnExit();
            throw new IOException("SHA-256 mismatch: got " + got);
        }
        if (!part.renameTo(modelFile)) {
            throw new IOException("cannot rename " + part + " to " + modelFile);
        }
        setBarProgress(100);
    }

    private void startServer() throws Exception {
        File bin = new File(getApplicationInfo().nativeLibraryDir, "libllamaserver.so");
        if (!bin.isFile()) throw new IOException("llama-server missing: " + bin.getAbsolutePath());
        if (!bin.canExecute() && !bin.setExecutable(true)) {
            throw new IOException("llama-server is not executable: " + bin.getAbsolutePath());
        }
        int threads = Math.max(2, Math.min(8, Runtime.getRuntime().availableProcessors()));
        File log = new File(getFilesDir(), "llama-server.log");
        ProcessBuilder pb = new ProcessBuilder(
                bin.getAbsolutePath(),
                "-m", modelFile.getAbsolutePath(),
                "--host", HOST,
                "--port", String.valueOf(PORT),
                "--alias", "littlebit",
                "--ctx-size", "4096",
                "--threads", String.valueOf(threads));
        pb.redirectErrorStream(true);
        pb.redirectOutput(ProcessBuilder.Redirect.appendTo(log));
        pb.environment().put("LD_LIBRARY_PATH", getApplicationInfo().nativeLibraryDir);
        setStatus("Starting llama-server on " + HOST + ":" + PORT + "\u2026");
        server = pb.start();
    }

    private void waitHealthy() throws Exception {
        URL health = new URL("http://" + HOST + ":" + PORT + "/health");
        long deadline = System.currentTimeMillis() + 180_000L;
        while (System.currentTimeMillis() < deadline) {
            if (server != null && !server.isAlive()) {
                throw new IOException("llama-server exited with code " + server.exitValue()
                        + " (log: " + new File(getFilesDir(), "llama-server.log") + ")");
            }
            HttpURLConnection hc = null;
            try {
                hc = (HttpURLConnection) health.openConnection();
                hc.setConnectTimeout(1000);
                hc.setReadTimeout(1000);
                int code = hc.getResponseCode();
                if (code == 200) return;
            } catch (IOException ignored) {
                // not listening yet
            } finally {
                if (hc != null) hc.disconnect();
            }
            Thread.sleep(500);
        }
        throw new IOException("server did not answer /health within 180 s");
    }

    private void showWebView() {
        webView = new WebView(this);
        WebSettings s = webView.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        webView.setWebViewClient(new WebViewClient());
        setContentView(webView);
        String base = "http://" + HOST + ":" + PORT + "/";
        try {
            webView.loadDataWithBaseURL(base, readAsset("chat.html"), "text/html", "UTF-8", null);
        } catch (IOException e) {
            webView.loadDataWithBaseURL(base,
                    "<h3 style='font-family:sans-serif;padding:16px'>UI asset missing: "
                            + e.getMessage() + "</h3>", "text/html", "UTF-8", null);
        }
    }

    private String readAsset(String name) throws IOException {
        try (InputStream in = getAssets().open(name);
             java.io.ByteArrayOutputStream out = new java.io.ByteArrayOutputStream()) {
            byte[] buf = new byte[8192];
            int n;
            while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
            return out.toString("UTF-8");
        }
    }

    @Override
    protected void onDestroy() {
        if (webView != null) webView.destroy();
        if (server != null) server.destroy();
        super.onDestroy();
    }

    private static String sha256(File f) throws Exception {
        MessageDigest d = MessageDigest.getInstance("SHA-256");
        try (InputStream in = new java.io.FileInputStream(f)) {
            byte[] buf = new byte[64 * 1024];
            int n;
            while ((n = in.read(buf)) > 0) d.update(buf, 0, n);
        }
        return toHex(d.digest());
    }

    private static String toHex(byte[] bytes) {
        StringBuilder sb = new StringBuilder(bytes.length * 2);
        for (byte b : bytes) sb.append(String.format("%02x", b));
        return sb.toString();
    }
}

package io.github.zlang8962art.screenshotcleaner;

import android.app.Activity;
import android.content.ClipData;
import android.content.Intent;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.graphics.Typeface;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.DocumentsContract;
import android.view.View;
import android.view.WindowInsets;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.IOException;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public final class MainActivity extends Activity {
    private static final int SELECT_IMAGES = 1;
    private static final int SELECT_OUTPUT = 2;
    private static final int EXPORT_REPORT = 3;

    private static final class Workflow {
        final LinkedHashSet<Uri> selected = new LinkedHashSet<>();
        JSONObject report;
        String details = "";
        String status = "就绪";
    }

    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final Workflow detection = new Workflow();
    private final Workflow cleanup = new Workflow();
    private Workflow active = detection;
    private Uri outputFolder;
    private boolean startAfterFolder;
    private boolean busy;
    private CheckBox stripIcc;
    private Button detectModeButton, cleanModeButton, selectButton, folderButton, actionButton, exportButton;
    private TextView instructions, selectionText, statusText, details;

    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        if (saved != null) {
            ArrayList<Uri> detected = saved.getParcelableArrayList("detectionSelection");
            ArrayList<Uri> cleaned = saved.getParcelableArrayList("cleanupSelection");
            if (detected != null) detection.selected.addAll(detected);
            if (cleaned != null) cleanup.selected.addAll(cleaned);
            if (saved.getBoolean("cleanMode")) active = cleanup;
            outputFolder = saved.getParcelable("output");
            startAfterFolder = saved.getBoolean("pending");
        }

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        int padding = dp(16);
        root.setPadding(padding, padding, padding, padding);
        root.setOnApplyWindowInsetsListener((view, insets) -> {
            if (Build.VERSION.SDK_INT >= 30) {
                android.graphics.Insets bars = insets.getInsets(WindowInsets.Type.systemBars());
                view.setPadding(padding + bars.left, padding + bars.top, padding + bars.right, padding + bars.bottom);
            } else {
                view.setPadding(padding, padding, padding, padding);
            }
            return insets;
        });
        setContentView(root);

        TextView title = addText(root, "截图隐私清理", 24);
        title.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        LinearLayout row = new LinearLayout(this);
        root.addView(row);
        detectModeButton = addButton(row, "检测", v -> showWorkflow(detection));
        cleanModeButton = addButton(row, "清理", v -> showWorkflow(cleanup));
        instructions = addText(root, "", 14);
        row = new LinearLayout(this);
        root.addView(row);
        selectButton = addButton(row, "选择图片", v -> selectImages());
        folderButton = addButton(row, "输出文件夹", v -> selectOutput(false));
        row = new LinearLayout(this);
        root.addView(row);
        actionButton = addButton(row, "", v -> {
            if (active == cleanup && outputFolder == null) selectOutput(true);
            else start();
        });
        exportButton = addButton(row, "导出报告", v -> chooseReport());

        selectionText = addText(root, "", 14);
        stripIcc = new CheckBox(this);
        stripIcc.setText("同时移除 ICC 色彩配置（可能改变显示颜色）");
        root.addView(stripIcc);
        statusText = addText(root, "就绪", 14);
        if (saved != null) stripIcc.setChecked(saved.getBoolean("strip"));

        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        root.addView(scroll, new LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, 0, 1));
        details = new TextView(this);
        details.setTextSize(15);
        details.setTextIsSelectable(true);
        details.setPadding(0, dp(12), 0, dp(12));
        scroll.addView(details);
        showWorkflow(active);
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private TextView addText(LinearLayout parent, String value, int size) {
        TextView text = new TextView(this);
        text.setText(value);
        text.setTextSize(size);
        text.setPadding(0, dp(5), 0, dp(5));
        parent.addView(text);
        return text;
    }

    private Button addButton(LinearLayout parent, String label, View.OnClickListener listener) {
        Button button = new Button(this);
        button.setText(label);
        button.setAllCaps(false);
        parent.addView(button, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1));
        button.setOnClickListener(listener);
        return button;
    }

    private void refresh() {
        boolean clean = active == cleanup;
        detectModeButton.setEnabled(!busy && clean);
        cleanModeButton.setEnabled(!busy && !clean);
        instructions.setText(clean ? "选取 JPEG / PNG，验证通过后保存清理副本。"
                                  : "选取原图或已保存的副本，查看文件中能识别的信息。");
        selectButton.setEnabled(!busy);
        folderButton.setVisibility(clean ? View.VISIBLE : View.GONE);
        folderButton.setEnabled(!busy);
        actionButton.setText(clean ? "清理并验证" : "开始检测");
        actionButton.setEnabled(!busy && !active.selected.isEmpty());
        exportButton.setEnabled(!busy && active.report != null);
        stripIcc.setVisibility(clean ? View.VISIBLE : View.GONE);
        stripIcc.setEnabled(!busy);
        String folder = outputFolder == null ? "未选输出文件夹"
            : "输出到 " + DocumentsContract.getTreeDocumentId(outputFolder);
        selectionText.setText("已选 " + active.selected.size() + " 张图片" + (clean ? " · " + folder : ""));
    }

    private void showWorkflow(Workflow workflow) {
        active = workflow;
        statusText.setText(active.status);
        details.setText(active.details);
        refresh();
    }

    private void selectImages() {
        Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        intent.setType("image/*");
        intent.putExtra(Intent.EXTRA_MIME_TYPES, new String[]{"image/jpeg", "image/png"});
        intent.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
        intent.putExtra(Intent.EXTRA_LOCAL_ONLY, true);
        intent.addCategory(Intent.CATEGORY_OPENABLE);
        launchPicker(intent, SELECT_IMAGES);
    }

    private void selectOutput(boolean startAfter) {
        startAfterFolder = startAfter;
        Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE);
        intent.putExtra(Intent.EXTRA_LOCAL_ONLY, true);
        launchPicker(intent, SELECT_OUTPUT);
    }

    private void chooseReport() {
        Intent intent = new Intent(Intent.ACTION_CREATE_DOCUMENT);
        intent.addCategory(Intent.CATEGORY_OPENABLE);
        intent.setType("application/json");
        intent.putExtra(Intent.EXTRA_LOCAL_ONLY, true);
        intent.putExtra(Intent.EXTRA_TITLE, "screenshot.report.json");
        launchPicker(intent, EXPORT_REPORT);
    }

    private void launchPicker(Intent intent, int requestCode) {
        try {
            startActivityForResult(intent, requestCode);
        } catch (android.content.ActivityNotFoundException exc) {
            Toast.makeText(this, "设备没有可用的系统文件选择器", Toast.LENGTH_LONG).show();
        }
    }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (result != RESULT_OK || data == null) {
            if (request == SELECT_OUTPUT) startAfterFolder = false;
            return;
        }
        if (request == SELECT_IMAGES) {
            active.selected.clear();
            ClipData items = data.getClipData();
            if (items != null) {
                for (int index = 0; index < items.getItemCount(); index++) {
                    Uri uri = items.getItemAt(index).getUri();
                    if (uri != null) active.selected.add(uri);
                }
            } else if (data.getData() != null) {
                active.selected.add(data.getData());
            }
            active.report = null;
            active.status = "就绪";
            active.details = "";
            showWorkflow(active);
        } else if (request == SELECT_OUTPUT && data.getData() != null) {
            outputFolder = data.getData();
            if (startAfterFolder) {
                startAfterFolder = false;
                start();
            }
        } else if (request == EXPORT_REPORT && data.getData() != null && active.report != null) {
            exportReport(data.getData());
        }
        refresh();
    }

    private void start() {
        boolean clean = active == cleanup;
        if (busy || active.selected.isEmpty() || (clean && outputFolder == null)) return;
        ArrayList<Uri> inputs = new ArrayList<>(active.selected);
        Uri folder = outputFolder;
        boolean strip = clean && stripIcc.isChecked();
        busy = true;
        active.report = null;
        details.setText("");
        statusText.setText("正在处理…");
        refresh();
        MobileCleaner cleaner = new MobileCleaner(getApplicationContext());
        worker.execute(() -> {
            JSONArray rows = new JSONArray();
            int errors = 0;
            for (Uri uri : inputs) {
                JSONObject row = cleaner.process(uri, folder, clean, strip);
                rows.put(row);
                if ("error".equals(row.optString("status"))) errors++;
                final int done = rows.length();
                runOnUiThread(() -> {
                    if (!isDestroyed()) statusText.setText("已处理 " + done + " / " + inputs.size() + " 张");
                });
            }
            JSONObject complete = new JSONObject();
            try {
                JSONArray reportRows = new JSONArray();
                for (int index = 0; index < rows.length(); index++) {
                    JSONObject entry = new JSONObject(rows.getJSONObject(index).toString());
                    entry.put("input", String.format(Locale.ROOT, "image-%03d", index + 1));
                    entry.remove("local_values");
                    reportRows.put(entry);
                }
                complete.put("schema_version", 2);
                complete.put("tool_version", versionName());
                complete.put("operation", clean ? "clean" : "inspect");
                complete.put("icc_policy", strip ? "strip" : "preserve");
                complete.put("files", reportRows);
            } catch (JSONException exc) {
                throw new AssertionError(exc);
            }
            final int failures = errors;
            runOnUiThread(() -> {
                if (isDestroyed()) return;
                active.report = complete;
                busy = false;
                active.details = formatRows(rows, clean);
                active.status = "已处理 " + rows.length() + " 张，失败 " + failures + " 张";
                showWorkflow(active);
            });
        });
    }

    private String versionName() {
        try {
            PackageInfo info = getPackageManager().getPackageInfo(getPackageName(), 0);
            return info.versionName;
        } catch (PackageManager.NameNotFoundException exc) {
            throw new AssertionError(exc);
        }
    }

    private void exportReport(Uri path) {
        try (OutputStream stream = getContentResolver().openOutputStream(path, "w")) {
            if (stream == null) throw new IOException();
            stream.write((active.report.toString(2) + "\n").getBytes(StandardCharsets.UTF_8));
            Toast.makeText(this, "已导出报告", Toast.LENGTH_SHORT).show();
        } catch (IOException | JSONException | RuntimeException exc) {
            Toast.makeText(this, "无法导出报告，请检查所选位置", Toast.LENGTH_LONG).show();
        }
    }

    private static String formatRows(JSONArray rows, boolean clean) {
        StringBuilder text = new StringBuilder();
        for (int i = 0; i < rows.length(); i++) {
            JSONObject row = rows.optJSONObject(i);
            text.append(row.optString("input")).append("\n");
            String state = row.optString("status");
            if ("error".equals(state)) {
                text.append("未输出　").append(row.optString("error")).append("\n");
            } else if ("inspected".equals(state)) {
                text.append("已检测\n");
            } else {
                text.append("已验证　").append(row.optString("output")).append("\n");
            }
            JSONObject values = row.optJSONObject("local_values");
            appendImage(text, row.optJSONObject("before"), clean ? "原图" : "所选图片",
                        values == null ? null : values.optJSONArray("before"));
            appendImage(text, row.optJSONObject("after"), row.isNull("output") ? "候选副本" : "已保存副本",
                        values == null ? null : values.optJSONArray("after"));
            JSONObject checks = row.optJSONObject("verification");
            if (checks != null && !"error".equals(state)) text.append("解码、像素和附加数据复核通过\n");
            appendStrings(text, row.optJSONArray("clean_blockers"));
            appendStrings(text, row.optJSONArray("notes"));
            text.append("\n");
        }
        return text.toString();
    }

    private static void appendImage(StringBuilder text, JSONObject image, String title, JSONArray values) {
        if (image == null) return;
        text.append(title).append("　").append(image.optString("format")).append("　")
            .append(image.optInt("width")).append(" × ").append(image.optInt("height")).append("　")
            .append(image.optLong("bytes")).append(" 字节\n");
        JSONObject summary = image.optJSONObject("metadata_summary");
        if (summary != null) {
            text.append("待移除或规范化 ").append(summary.optInt("to_remove_or_normalize"))
                .append(" 项 · 保留 ").append(summary.optInt("retained")).append(" 项\n");
        }
        JSONArray blocks = image.optJSONArray("blocks");
        for (int i = 0; blocks != null && i < blocks.length(); i++) {
            JSONObject block = blocks.optJSONObject(i);
            String action = block.optString("action");
            text.append("  ").append("keep".equals(action) ? "保留" : "normalize".equals(action) ? "规范化" : "移除")
                .append("　").append(block.optString("marker")).append(" ").append(block.optString("kind"))
                .append("　").append(block.optLong("byte_count")).append(" 字节\n");
            appendFields(text, "    字段　", block.optJSONArray("fields"));
        }
        appendFields(text, "  EXIF 字段　", image.optJSONArray("exif_fields_detected"));
        if (values != null && values.length() > 0) {
            text.append("  可读取的值（仅本机显示）\n");
            for (int index = 0; index < values.length(); index++) {
                JSONObject item = values.optJSONObject(index);
                text.append("    ").append(item.optString("name")).append("　")
                    .append(item.optString("value")).append("\n");
            }
        }
    }

    private static void appendFields(StringBuilder text, String label, JSONArray values) {
        if (values == null || values.length() == 0) return;
        text.append(label);
        for (int index = 0; index < values.length(); index++) {
            if (index != 0) text.append("、");
            text.append(values.optString(index));
        }
        text.append("\n");
    }

    private static void appendStrings(StringBuilder text, JSONArray values) {
        for (int index = 0; values != null && index < values.length(); index++) {
            text.append(values.optString(index)).append("\n");
        }
    }

    @Override protected void onSaveInstanceState(Bundle state) {
        state.putParcelableArrayList("detectionSelection", new ArrayList<>(detection.selected));
        state.putParcelableArrayList("cleanupSelection", new ArrayList<>(cleanup.selected));
        state.putBoolean("cleanMode", active == cleanup);
        state.putParcelable("output", outputFolder);
        state.putBoolean("pending", startAfterFolder);
        state.putBoolean("strip", stripIcc.isChecked());
        super.onSaveInstanceState(state);
    }

    @Override protected void onDestroy() {
        worker.shutdown();
        super.onDestroy();
    }
}

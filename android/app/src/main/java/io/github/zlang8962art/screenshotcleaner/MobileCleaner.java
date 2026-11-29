package io.github.zlang8962art.screenshotcleaner;

import android.content.ContentResolver;
import android.content.Context;
import android.database.Cursor;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.ColorSpace;
import android.net.Uri;
import android.os.Build;
import android.provider.DocumentsContract;
import android.provider.OpenableColumns;

import androidx.exifinterface.media.ExifInterface;
import com.chaquo.python.Python;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.ByteBuffer;
import java.nio.IntBuffer;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.Arrays;
import java.util.UUID;

final class MobileCleaner {
    private static final long MAX_BYTES = 64L * 1024 * 1024;
    private static final String[] EXIF_NAMES = {
        "ImageDescription", "Make", "Model", "Software", "DateTime", "DateTimeOriginal",
        "DateTimeDigitized", "OffsetTime", "OffsetTimeOriginal", "OffsetTimeDigitized",
        "SubSecTime", "SubSecTimeOriginal", "SubSecTimeDigitized", "Artist", "Copyright",
        "UserComment", "MakerNote", "ImageUniqueID", "CameraOwnerName", "BodySerialNumber", "LensSerialNumber",
        "LensMake", "LensModel", "ImageWidth", "ImageLength", "PixelXDimension", "PixelYDimension",
        "ExposureTime", "FNumber", "FocalLength", "PhotographicSensitivity", "Flash", "WhiteBalance",
        "GPSLatitudeRef", "GPSLatitude", "GPSLongitudeRef", "GPSLongitude", "GPSAltitudeRef",
        "GPSAltitude", "GPSTimeStamp", "GPSDateStamp", "GPSProcessingMethod", "GPSAreaInformation"
    };
    private final ContentResolver resolver;
    private final File cache;

    MobileCleaner(Context context) {
        resolver = context.getContentResolver();
        cache = context.getCacheDir();
    }

    JSONObject process(Uri source, Uri outputFolder, boolean clean, boolean stripIcc) {
        JSONObject result = new JSONObject();
        File stagedInput = null;
        File stagedOutput = null;
        String name = "图片";
        try {
            name = documentName(source);
            stagedInput = File.createTempFile("sc-in-", ".tmp", cache);
            try (InputStream input = resolver.openInputStream(source);
                 OutputStream output = new FileOutputStream(stagedInput)) {
                copyLimited(input, output);
            }
            if (clean) {
                stagedOutput = File.createTempFile("sc-out-", ".tmp", cache);
            }
            String analysis = Python.getInstance().getModule("mobile_bridge").callAttr(
                "inspect", stagedInput.getAbsolutePath(),
                stagedOutput == null ? "" : stagedOutput.getAbsolutePath(), clean, stripIcc, true).toString();
            result = new JSONObject(analysis);
            result.put("input", name);
            JSONObject before = result.optJSONObject("before");
            if (before == null) {
                return result;
            }

            readExif(stagedInput, result, before);
            if (!clean || "error".equals(result.optString("status"))) {
                return result;
            }
            JSONArray blockers = result.getJSONArray("clean_blockers");
            if (blockers.length() > 0) {
                throw new IOException("SC:" + blockers.getString(0));
            }

            JSONObject verified = result.getJSONObject("verification");
            JSONObject after = result.getJSONObject("after");
            after.put("exif_fields_detected", new JSONArray());
            int width = before.getInt("width");
            int height = before.getInt("height");
            byte[] inputPixels = pixels(stagedInput, width, height);
            verified.put("decoded_input", true);
            byte[] outputPixels = pixels(stagedOutput, width, height);
            verified.put("decoded_output", true);
            boolean identical = Arrays.equals(inputPixels, outputPixels);
            verified.put("decoded_pixels_identical", identical);
            if (!identical) {
                throw new IOException("SC:Android 解码后的像素存在差异");
            }
            String format = before.getString("format");
            Uri written = writeCopy(source, outputFolder, stagedOutput, format);
            result.put("output", documentName(written));
        } catch (IOException exc) {
            String message = exc.getMessage();
            fail(result, name, message != null && message.startsWith("SC:") ? message.substring(3)
                 : "读取、解码或写出失败。请检查图片与输出文件夹");
        } catch (OutOfMemoryError exc) {
            fail(result, name, "当前设备内存不足，跳过了这张图");
        } catch (RuntimeException | JSONException exc) {
            fail(result, name, "处理失败（" + exc.getClass().getSimpleName() + "）");
        } finally {
            if (stagedInput != null) stagedInput.delete();
            if (stagedOutput != null) stagedOutput.delete();
        }
        return result;
    }

    private void readExif(File image, JSONObject row, JSONObject before)
            throws IOException, JSONException {
        JSONArray names = new JSONArray();
        before.put("exif_fields_detected", names);
        int count = row.optInt("exif_count");
        if (count == 0) {
            return;
        }
        JSONArray blockers = row.getJSONArray("clean_blockers");
        if (count > 1) {
            blockers.put("含多个 EXIF 块，Android 版无法核对所有方向值");
        }
        ExifInterface exif = new ExifInterface(image);
        JSONArray values = row.getJSONObject("local_values").getJSONArray("before");
        for (String tag : EXIF_NAMES) {
            if (hasStoredAttribute(exif, tag)) appendExifAttribute(exif, names, values, tag);
        }
        if (hasStoredAttribute(exif, "GPSLatitude") || hasStoredAttribute(exif, "GPSLongitude")) {
            names.put("GPSInfo");
        }
        if (exif.hasAttribute(ExifInterface.TAG_ORIENTATION)) {
            boolean stored = hasStoredAttribute(exif, ExifInterface.TAG_ORIENTATION);
            if (stored) appendExifAttribute(exif, names, values, ExifInterface.TAG_ORIENTATION);
            int orientation = exif.getAttributeInt(ExifInterface.TAG_ORIENTATION, -1);
            if (orientation == 0) {
                if (stored) row.getJSONArray("notes").put("EXIF 方向值 0 未定义旋转或翻转");
            } else if (orientation != ExifInterface.ORIENTATION_NORMAL) {
                blockers.put("EXIF 方向不是默认值，移除可能改变显示方向");
            }
        }
    }

    private static boolean hasStoredAttribute(ExifInterface exif, String tag) {
        // AndroidX also supplies compatibility defaults without offsets into the file.
        long[] range = exif.getAttributeRange(tag);
        return range != null && range[0] >= 0 && range[1] > 0;
    }

    private static void appendExifAttribute(ExifInterface exif, JSONArray names, JSONArray values,
                                            String tag) throws JSONException {
        names.put(tag);
        String value = "MakerNote".equals(tag) ? "厂商私有数据" : exif.getAttribute(tag);
        if (value == null) return;
        if (value.length() > 512) value = value.substring(0, 512) + " …（已截断）";
        values.put(new JSONObject().put("name", "EXIF " + tag)
                   .put("value", value.replaceAll("[\\p{Cntrl}\\p{Cf}]", " ")));
    }

    private static byte[] pixels(File file, int width, int height) throws IOException {
        if ((long) width * height * 4 > Runtime.getRuntime().maxMemory() / 2) {
            throw new IOException("SC:图像超过这台设备的安全解码容量");
        }
        BitmapFactory.Options options = new BitmapFactory.Options();
        options.inScaled = false;
        options.inPreferredConfig = Bitmap.Config.ARGB_8888;
        options.inPremultiplied = false;
        if (Build.VERSION.SDK_INT >= 26) {
            options.inPreferredColorSpace = ColorSpace.get(ColorSpace.Named.SRGB);
        }
        Bitmap bitmap = BitmapFactory.decodeFile(file.getAbsolutePath(), options);
        if (bitmap == null) {
            throw new IOException("SC:图像无法完整解码");
        }
        try {
            if (bitmap.getWidth() != width || bitmap.getHeight() != height) {
                throw new IOException("SC:解码尺寸与文件结构不一致");
            }
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            int[] pixels = new int[width];
            byte[] row = new byte[width * 4];
            IntBuffer byteView = ByteBuffer.wrap(row).asIntBuffer();
            for (int y = 0; y < height; y++) {
                bitmap.getPixels(pixels, 0, width, 0, y, width, 1);
                byteView.clear();
                byteView.put(pixels);
                digest.update(row);
            }
            return digest.digest();
        } catch (NoSuchAlgorithmException exc) {
            throw new AssertionError(exc);
        } finally {
            bitmap.recycle();
        }
    }

    private Uri writeCopy(Uri source, Uri folder, File candidate, String format)
            throws IOException {
        Uri parent = DocumentsContract.buildDocumentUriUsingTree(folder, DocumentsContract.getTreeDocumentId(folder));
        String mime = format.equals("PNG") ? "image/png" : "image/jpeg";
        String suffix = format.equals("PNG") ? ".png" : ".jpg";
        String identifier = UUID.randomUUID().toString().replace("-", "").substring(0, 16);
        Uri created = DocumentsContract.createDocument(resolver, parent, mime, "image-" + identifier + suffix);
        if (created == null) throw new IOException("SC:无法创建清理副本");
        if (source.getAuthority() != null && source.getAuthority().equals(created.getAuthority())
                && DocumentsContract.getDocumentId(source).equals(DocumentsContract.getDocumentId(created))) {
            throw new IOException("SC:输出位置与原图相同，已停止");
        }
        try (InputStream input = new FileInputStream(candidate);
             OutputStream output = resolver.openOutputStream(created, "w")) {
            copyLimited(input, output);
        } catch (IOException | RuntimeException exc) {
            try {
                DocumentsContract.deleteDocument(resolver, created);
            } catch (IOException | RuntimeException ignored) {
                // The provider may disallow cleanup of a document it failed to write.
            }
            throw exc;
        }
        return created;
    }

    private String documentName(Uri uri) {
        try (Cursor cursor = resolver.query(uri, new String[]{OpenableColumns.DISPLAY_NAME}, null, null, null)) {
            if (cursor != null && cursor.moveToFirst()) {
                String name = cursor.getString(0);
                if (name != null && !name.isEmpty()) return name;
            }
        } catch (RuntimeException ignored) {
        }
        return "图片";
    }

    static void copyLimited(InputStream input, OutputStream output) throws IOException {
        if (input == null || output == null) throw new IOException("SC:无法打开文件");
        byte[] block = new byte[64 * 1024];
        long count = 0;
        for (int size; (size = input.read(block)) != -1;) {
            count += size;
            if (count > MAX_BYTES) throw new IOException("SC:超过单文件 64 MiB 上限");
            output.write(block, 0, size);
        }
        output.flush();
    }

    private static void fail(JSONObject result, String name, String message) {
        try {
            result.put("input", name);
            result.put("status", "error");
            result.put("error", message);
            result.put("output", JSONObject.NULL);
        } catch (JSONException exc) {
            throw new AssertionError(exc);
        }
    }
}

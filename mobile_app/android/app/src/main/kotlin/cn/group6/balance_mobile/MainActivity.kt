package cn.group6.balance_mobile

import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import android.media.MediaMetadataRetriever

class MainActivity : FlutterActivity() {
    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "cn.group6.balance_mobile/video")
            .setMethodCallHandler { call, result ->
                if (call.method != "duration" && call.method != "recordedAt") {
                    result.notImplemented()
                    return@setMethodCallHandler
                }
                val retriever = MediaMetadataRetriever()
                try {
                    retriever.setDataSource(call.argument<String>("path"))
                    if (call.method == "duration") {
                        result.success(retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION)?.toLongOrNull())
                    } else {
                        result.success(retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DATE))
                    }
                } catch (_: Exception) { result.success(null) }
                finally { retriever.release() }
            }
    }
}

import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:video_player/video_player.dart';

import 'session.dart';

Uri? recordVideoUri(Session session, String recordId, Object? path) {
  // Authorize only the media endpoint for this record on the selected PC.
  final expected = '/api/records/${Uri.encodeComponent(recordId)}/video';
  if (path != expected || session.token == null) return null;
  return Uri.parse(session.server).resolve(expected);
}

Duration? videoPosition(Object? value) {
  final seconds = double.tryParse(value?.toString() ?? '');
  if (seconds == null || !seconds.isFinite || seconds < 0 || seconds > 86400) {
    return null;
  }
  return Duration(milliseconds: (seconds * 1000).round());
}

String videoClock(Duration time) {
  final minutes = time.inMinutes.toString().padLeft(2, '0');
  final seconds = (time.inSeconds % 60).toString().padLeft(2, '0');
  return '$minutes:$seconds';
}

Future<Duration?> openRecordVideo(
  BuildContext context, {
  required Session session,
  required Uri uri,
  Duration start = Duration.zero,
  bool pickPosition = false,
}) => Navigator.of(context).push<Duration>(
  MaterialPageRoute(
    builder: (_) => _RecordVideo(
      uri: uri,
      token: session.token!,
      start: start,
      pickPosition: pickPosition,
    ),
  ),
);

class _RecordVideo extends StatefulWidget {
  const _RecordVideo({
    required this.uri,
    required this.token,
    required this.start,
    required this.pickPosition,
  });

  final Uri uri;
  final String token;
  final Duration start;
  final bool pickPosition;

  @override
  State<_RecordVideo> createState() => _RecordVideoState();
}

class _RecordVideoState extends State<_RecordVideo> {
  late final VideoPlayerController player;
  late final Future<void> initialization;
  double? dragging;

  @override
  void initState() {
    super.initState();
    player = VideoPlayerController.networkUrl(
      widget.uri,
      httpHeaders: {'Authorization': 'Bearer ${widget.token}'},
    );
    initialization = initialize();
  }

  Future<void> initialize() async {
    await player.initialize();
    if (mounted && widget.start > Duration.zero) await seek(widget.start);
  }

  Future<void> seek(Duration position) => player.seekTo(
    Duration(
      milliseconds: position.inMilliseconds.clamp(
        0,
        math.max(0, player.value.duration.inMilliseconds - 1),
      ),
    ),
  );

  @override
  void dispose() {
    player.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('原始校验视频')),
    body: FutureBuilder<void>(
      future: initialization,
      builder: (context, snapshot) {
        if (snapshot.hasError) return playbackError();
        if (snapshot.connectionState != ConnectionState.done) {
          return const Center(child: CircularProgressIndicator());
        }
        return ValueListenableBuilder<VideoPlayerValue>(
          valueListenable: player,
          builder: (context, value, _) {
            if (value.hasError) return playbackError();
            final max = math.max(1, value.duration.inMilliseconds).toDouble();
            final position =
                (dragging ?? value.position.inMilliseconds.toDouble()).clamp(
                  0.0,
                  max,
                );
            return ListView(
              padding: const EdgeInsets.all(20),
              children: [
                ColoredBox(
                  color: Colors.black,
                  child: AspectRatio(
                    aspectRatio: value.aspectRatio,
                    child: VideoPlayer(player),
                  ),
                ),
                Slider(
                  label: videoClock(Duration(milliseconds: position.round())),
                  value: position,
                  max: max,
                  onChanged: (ms) => setState(() => dragging = ms),
                  onChangeEnd: (ms) async {
                    await seek(Duration(milliseconds: ms.round()));
                    if (mounted) setState(() => dragging = null);
                  },
                ),
                Text(
                  '${videoClock(Duration(milliseconds: position.round()))} / '
                  '${videoClock(value.duration)}',
                  textAlign: TextAlign.center,
                ),
                Row(
                  mainAxisAlignment: MainAxisAlignment.center,
                  children: [
                    IconButton(
                      tooltip: '后退 1 秒',
                      onPressed: () =>
                          seek(value.position - const Duration(seconds: 1)),
                      icon: const Icon(Icons.fast_rewind_rounded),
                    ),
                    IconButton(
                      tooltip: value.isPlaying ? '暂停' : '播放',
                      onPressed: value.isPlaying ? player.pause : player.play,
                      icon: Icon(
                        value.isPlaying ? Icons.pause : Icons.play_arrow,
                      ),
                    ),
                    IconButton(
                      tooltip: '前进 1 秒',
                      onPressed: () =>
                          seek(value.position + const Duration(seconds: 1)),
                      icon: const Icon(Icons.fast_forward_rounded),
                    ),
                  ],
                ),
                if (widget.pickPosition)
                  FilledButton(
                    onPressed:
                        dragging != null || value.duration <= Duration.zero
                        ? null
                        : () => Navigator.pop(
                            context,
                            Duration(
                              milliseconds: value.position.inMilliseconds.clamp(
                                0,
                                value.duration.inMilliseconds - 1,
                              ),
                            ),
                          ),
                    child: const Text('使用当前时间点'),
                  ),
              ],
            );
          },
        );
      },
    ),
  );

  Widget playbackError() => const Center(
    child: Padding(
      padding: EdgeInsets.all(24),
      child: Text('视频无法播放，请检查电脑服务和原视频后重新打开。'),
    ),
  );
}

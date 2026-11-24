import 'package:flutter/material.dart';

import 'collection_draft.dart';
import 'upload.dart';

class CollectionQueuePage extends StatelessWidget {
  const CollectionQueuePage({super.key, required this.queue});
  final CollectionQueue queue;

  Future<void> edit(BuildContext context, String id) async {
    if (queue.active == id) return;
    queue.editing = id;
    await Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (_) =>
            UploadScreen(session: queue.session, queue: queue, draftId: id),
      ),
    );
    await queue.drain();
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('待上传')),
    body: AnimatedBuilder(
      animation: queue,
      builder: (context, _) => ListView(
        padding: const EdgeInsets.all(16),
        children: [
          if (queue.entries.isEmpty) const ListTile(title: Text('没有待传视频')),
          if (queue.entries.isNotEmpty) ...[
            TextButton.icon(
              onPressed: queue.active == null ? queue.drain : null,
              icon: const Icon(Icons.sync),
              label: const Text('立即补传'),
            ),
            if (queue.message != null) Text(queue.message!),
          ],
          for (final entry in queue.entries)
            Card(
              child: ListTile(
                title: Text(
                  (entry['balanceName'] ?? entry['filename'] ?? '校验视频')
                      .toString(),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
                subtitle: queue.active == entry['id']
                    ? LinearProgressIndicator(value: queue.progress)
                    : Text(
                        (entry['issue'] ??
                                (entry['fields'] == null
                                    ? '待补充采集信息'
                                    : '等待连接电脑'))
                            .toString(),
                      ),
                trailing: queue.active == entry['id']
                    ? null
                    : const Icon(Icons.chevron_right),
                onTap: queue.active == entry['id']
                    ? null
                    : () => edit(context, entry['id'] as String),
              ),
            ),
        ],
      ),
    ),
  );
}

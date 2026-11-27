import 'package:flutter/material.dart';

const navy = Color(0xff19375b);
const blue = Color(0xff3076b8);

Widget note(String text, {bool error = false}) => Container(
  width: double.infinity,
  padding: const EdgeInsets.all(14),
  decoration: BoxDecoration(
    color: error ? const Color(0xfffff5df) : const Color(0xffedf3f9),
    borderRadius: BorderRadius.circular(6),
    border: Border.all(
      color: error ? const Color(0xffefb94a) : const Color(0xffc8d6e6),
    ),
  ),
  child: Text(
    text,
    style: TextStyle(
      color: error ? const Color(0xff9b6100) : const Color(0xff19375b),
    ),
  ),
);

class SectionHeading extends StatelessWidget {
  const SectionHeading(this.title, {super.key, this.subtitle});
  final String title;
  final String? subtitle;
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 12),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          title,
          style: const TextStyle(
            fontSize: 18,
            fontWeight: FontWeight.bold,
            color: navy,
          ),
        ),
        if (subtitle != null) ...[
          const SizedBox(height: 6),
          Text(
            subtitle!,
            style: const TextStyle(color: Color(0xff647b98), height: 1.5),
          ),
        ],
      ],
    ),
  );
}

class StatusTag extends StatelessWidget {
  const StatusTag(this.text, {super.key, this.value});
  final String text;
  final dynamic value;
  @override
  Widget build(BuildContext context) {
    final Color color = switch (value) {
      'pass' ||
      'confirmed' ||
      'completed' ||
      'usable' => const Color(0xff288447),
      'fail' || 'failed' || 'unusable' => const Color(0xffba3025),
      'draft' || 'pending_review' || 'returned' => const Color(0xff946200),
      _ => blue,
    };
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.09),
        borderRadius: BorderRadius.circular(4),
      ),
      child: Text(
        text,
        style: TextStyle(color: color, fontWeight: FontWeight.w600),
      ),
    );
  }
}

class ProcessingSteps extends StatelessWidget {
  const ProcessingSteps({super.key, required this.status, required this.stage});
  final String? status, stage;
  @override
  Widget build(BuildContext context) {
    const stages = ['preprocessing', 'recognizing', 'evaluating', 'saving'];
    const titles = ['视频预处理', '示值与时间提取', '规则判定与九次校验', '生成校验记录'];
    final index = stages.indexOf(stage ?? '');
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          children: [
            const Row(
              children: [
                Icon(Icons.check_circle, color: Color(0xff288447), size: 22),
                SizedBox(width: 12),
                Expanded(
                  child: Text(
                    '视频上传',
                    style: TextStyle(fontWeight: FontWeight.bold),
                  ),
                ),
                Text('已完成'),
              ],
            ),
            for (var i = 0; i < stages.length; i++) ...[
              const Divider(height: 28),
              Builder(
                builder: (_) {
                  final done =
                      status == 'completed' || (index >= 0 && i < index);
                  final current = status == 'processing' && i == index;
                  final failed = status == 'failed' && i == index;
                  final color = done
                      ? const Color(0xff288447)
                      : failed
                      ? const Color(0xffba3025)
                      : current
                      ? blue
                      : const Color(0xff7e8ca0);
                  return Row(
                    children: [
                      Icon(
                        done
                            ? Icons.check_circle
                            : failed
                            ? Icons.error
                            : current
                            ? Icons.radio_button_checked
                            : Icons.radio_button_unchecked,
                        color: color,
                        size: 22,
                      ),
                      const SizedBox(width: 12),
                      Expanded(
                        child: Text(
                          titles[i],
                          style: TextStyle(
                            fontWeight: current
                                ? FontWeight.bold
                                : FontWeight.normal,
                          ),
                        ),
                      ),
                      const SizedBox(width: 8),
                      Text(
                        done
                            ? '已完成'
                            : failed
                            ? '失败'
                            : current
                            ? '进行中'
                            : status == 'failed'
                            ? '未完成'
                            : index < 0 && status == 'processing'
                            ? '待更新'
                            : '等待中',
                        style: TextStyle(color: color),
                      ),
                    ],
                  );
                },
              ),
            ],
          ],
        ),
      ),
    );
  }
}

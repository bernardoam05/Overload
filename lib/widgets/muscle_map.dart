import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../app/theme.dart';
import '../domain/enums.dart';
import '../domain/ranks.dart';

enum MuscleView {
  front('Frente'),
  back('Costas');

  const MuscleView(this.label);
  final String label;
}

/// Body silhouette, front and back, with masks painted over it: each layer
/// takes its hue from the given colour and its lightness from the body below,
/// so the muscle shading stays visible.
///
/// Images come from tools/blender/render_muscles.py: `body_<view>` is the
/// shaded body, `<view>_rank_<group>` a mask per [RankGroup] and
/// `<view>_<muscle>` a mask per [Muscle].
class MuscleMap extends StatefulWidget {
  const MuscleMap({super.key, required this.layers});

  /// Every ranked group in its tier colour; groups without a rank stay
  /// unpainted.
  factory MuscleMap.ranks(Map<RankGroup, RankStanding> groups, {Key? key}) =>
      MuscleMap(
        key: key,
        layers: {
          for (final e in groups.entries)
            if (e.value.bestExerciseId != null)
              rankMask(e.key): Brand.tierColor(e.value.tier),
        },
      );

  /// The muscles an exercise works: [primary] in [color], [secondary] in a
  /// lighter tint of it.
  factory MuscleMap.exercise({
    Key? key,
    required Muscle primary,
    List<Muscle> secondary = const [],
    required Color color,
  }) => MuscleMap(
    key: key,
    layers: {
      for (final m in secondary)
        if (hasMask(m) && m != primary) m.name: color.withValues(alpha: 0.45),
      if (hasMask(primary)) primary.name: color,
    },
  );

  /// Mask name → colour, painted in order (later layers on top).
  final Map<String, Color> layers;

  static const aspectRatio = 640 / 1024;

  /// Decode width: the map is drawn about 180 logical px wide, so this
  /// covers up to a 2.2× screen while keeping each image near 1 MB in memory.
  static const decodeWidth = 400;

  /// [Muscle]s with a place on the body; the others have no mask.
  static bool hasMask(Muscle m) => m != Muscle.fullBody && m != Muscle.cardio;

  static String rankMask(RankGroup group) => 'rank_${group.name}';

  static String bodyAsset(MuscleView view) =>
      'assets/muscles/body_${view.name}.webp';

  static String maskAsset(MuscleView view, String mask) =>
      'assets/muscles/${view.name}_$mask.webp';

  /// Decodes the images a map with these [masks] needs ahead of time, e.g.
  /// before a screen opens. Safe to call more than once.
  static Future<void> precache(Iterable<String> masks) =>
      _ImageCache.loadAll(_assetsFor(masks));

  static List<String> _assetsFor(Iterable<String> masks) => [
    for (final v in MuscleView.values) ...[
      bodyAsset(v),
      for (final m in masks) maskAsset(v, m),
    ],
  ];

  @override
  State<MuscleMap> createState() => _MuscleMapState();
}

/// Decoded images shared by every map for the whole app run, loaded on
/// first use only.
abstract final class _ImageCache {
  static final _pending = <String, Future<ui.Image>>{};
  static final _ready = <String, ui.Image>{};

  static Future<ui.Image> _load(String asset) => _pending[asset] ??= () async {
    final data = await rootBundle.load(asset);
    final codec = await ui.instantiateImageCodec(
      data.buffer.asUint8List(),
      targetWidth: MuscleMap.decodeWidth,
    );
    return _ready[asset] = (await codec.getNextFrame()).image;
  }();

  static Future<void> loadAll(Iterable<String> assets) =>
      Future.wait(assets.map(_load));

  static bool hasAll(Iterable<String> assets) =>
      assets.every(_ready.containsKey);

  static ui.Image get(String asset) => _ready[asset]!;
}

class _MuscleMapState extends State<MuscleMap> {
  late List<String> _assets;
  late Future<void> _future;

  @override
  void initState() {
    super.initState();
    _prepare();
  }

  @override
  void didUpdateWidget(MuscleMap old) {
    super.didUpdateWidget(old);
    if (!_sameKeys(old.layers, widget.layers)) _prepare();
  }

  void _prepare() {
    _assets = MuscleMap._assetsFor(widget.layers.keys);
    _future = _ImageCache.loadAll(_assets);
  }

  static bool _sameKeys(Map<String, Color> a, Map<String, Color> b) =>
      a.length == b.length && a.keys.every(b.containsKey);

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return FutureBuilder<void>(
      future: _future,
      builder: (context, snap) {
        // Images decoded earlier paint on the first frame, without waiting
        // for a round trip through the future.
        final ready =
            snap.connectionState == ConnectionState.done && !snap.hasError ||
            _ImageCache.hasAll(_assets);
        return Row(
          children: [
            for (final view in MuscleView.values)
              Expanded(
                child: Column(
                  children: [
                    AspectRatio(
                      aspectRatio: MuscleMap.aspectRatio,
                      child: ready
                          ? CustomPaint(
                              painter: _MuscleMapPainter(
                                body: _ImageCache.get(
                                  MuscleMap.bodyAsset(view),
                                ),
                                layers: [
                                  for (final MapEntry(key: mask, value: color)
                                      in widget.layers.entries)
                                    (
                                      _ImageCache.get(
                                        MuscleMap.maskAsset(view, mask),
                                      ),
                                      color,
                                    ),
                                ],
                              ),
                            )
                          : const SizedBox.shrink(),
                    ),
                    Text(
                      view.label,
                      style: theme.textTheme.labelSmall?.copyWith(
                        color: theme.colorScheme.onSurfaceVariant,
                      ),
                    ),
                  ],
                ),
              ),
          ],
        );
      },
    );
  }
}

class _MuscleMapPainter extends CustomPainter {
  _MuscleMapPainter({required this.body, required this.layers});

  final ui.Image body;
  final List<(ui.Image, Color)> layers;

  @override
  void paint(Canvas canvas, Size size) {
    final src = Rect.fromLTWH(
      0,
      0,
      body.width.toDouble(),
      body.height.toDouble(),
    );
    final dst = Offset.zero & size;
    canvas.drawImageRect(
      body,
      src,
      dst,
      Paint()..filterQuality = FilterQuality.medium,
    );
    for (final (mask, color) in layers) {
      // The mask, flooded with the colour, takes its hue from it and its
      // lightness from the body below (BlendMode.color).
      canvas.drawImageRect(
        mask,
        src,
        dst,
        Paint()
          ..filterQuality = FilterQuality.medium
          ..colorFilter = ColorFilter.mode(color, BlendMode.srcIn)
          ..blendMode = BlendMode.color,
      );
    }
  }

  @override
  bool shouldRepaint(_MuscleMapPainter old) {
    if (old.body != body || old.layers.length != layers.length) return true;
    for (var i = 0; i < layers.length; i++) {
      if (old.layers[i] != layers[i]) return true;
    }
    return false;
  }
}

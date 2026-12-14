import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:overload/domain/ranks.dart';
import 'package:overload/widgets/rank_badge.dart';

void main() {
  test('every tier and division has a badge asset', () {
    final paths = <String>{};
    for (var t = 0; t < tiers.length; t++) {
      for (var d = 0; d < 3; d++) {
        final s = RankStanding(score: t + d / 3 + 0.01);
        final path = RankBadge.assetFor(s);
        expect(File(path).existsSync(), isTrue, reason: path);
        paths.add(path);
      }
    }
    // Lenda has no divisions, so it always maps to lenda_i.
    expect(paths.length, (tiers.length - 1) * 3 + 1);
    expect(
      RankBadge.assetFor(const RankStanding(score: 3.5)),
      'assets/ranks/ouro_ii.webp',
    );
    expect(
      RankBadge.assetFor(const RankStanding(score: 0)),
      'assets/ranks/ferro_iii.webp',
    );
  });
}

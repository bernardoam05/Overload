import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:overload/domain/enums.dart';
import 'package:overload/domain/ranks.dart';
import 'package:overload/widgets/muscle_map.dart';

void main() {
  test('every view has a body, a mask per rank group and per muscle', () {
    final masks = [
      for (final g in RankGroup.values) MuscleMap.rankMask(g),
      for (final m in Muscle.values)
        if (MuscleMap.hasMask(m)) m.name,
    ];
    for (final view in MuscleView.values) {
      final body = MuscleMap.bodyAsset(view);
      expect(File(body).existsSync(), isTrue, reason: body);
      for (final mask in masks) {
        final path = MuscleMap.maskAsset(view, mask);
        expect(File(path).existsSync(), isTrue, reason: path);
      }
    }
  });

  test('exercise map: primary on top, secondaries lighter, no unmapped', () {
    final map = MuscleMap.exercise(
      primary: Muscle.chest,
      secondary: const [Muscle.triceps, Muscle.cardio, Muscle.chest],
      color: const Color(0xFFFF0000),
    );
    expect(map.layers.keys, ['triceps', 'chest']);
    expect(map.layers['chest']!.a, 1.0);
    expect(map.layers['triceps']!.a, lessThan(1.0));
  });

  Future<void> pumpMap(WidgetTester tester, MuscleMap map) async {
    // Asset decoding is real async work, outside the fake test clock.
    await tester.runAsync(() => MuscleMap.precache(map.layers.keys));
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(body: SizedBox(width: 360, child: map)),
      ),
    );
    await tester.pump();
  }

  testWidgets('ranks map paints both views', (tester) async {
    await pumpMap(
      tester,
      MuscleMap.ranks({
        for (final g in RankGroup.values)
          g: RankStanding(score: 3.5, group: g, bestExerciseId: 1),
      }),
    );
    expect(find.text('Frente'), findsOneWidget);
    expect(find.text('Costas'), findsOneWidget);
    expect(
      find.descendant(
        of: find.byType(MuscleMap),
        matching: find.byType(CustomPaint),
      ),
      findsNWidgets(2),
    );
    expect(tester.takeException(), isNull);
  });

  testWidgets('exercise map paints both views', (tester) async {
    await pumpMap(
      tester,
      MuscleMap.exercise(
        primary: Muscle.sideDelts,
        secondary: const [Muscle.traps, Muscle.triceps],
        color: Colors.orange,
      ),
    );
    expect(
      find.descendant(
        of: find.byType(MuscleMap),
        matching: find.byType(CustomPaint),
      ),
      findsNWidgets(2),
    );
    expect(tester.takeException(), isNull);
  });
}

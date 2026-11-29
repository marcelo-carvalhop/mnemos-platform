import 'api.dart';

/// §8.4 — export and deletion, which are LGPD rights rather than features.
class AccountApi {
  const AccountApi(this.api);

  final Api api;

  /// Everything the account holds. The raw rows, not a rendered report: §3
  /// makes the review log the source of truth, so the rows are what makes
  /// this an export rather than a souvenir.
  Future<Map<String, Object?>> export() => api.get('/v1/account/export');

  /// O plano da conta e o limite de baralhos (null = sem limite). Vem da
  /// carteira de IA, que já sabe o plano.
  Future<({String tier, int? deckLimit})> plan() async {
    final body = await api.get('/v1/credits');
    return (
      tier: body['tier'] as String? ?? 'gratis',
      deckLimit: (body['deck_limit'] as num?)?.toInt(),
    );
  }

  /// Deletes the account and everything it holds. Not undoable.
  ///
  /// The confirmation is typed, not tapped, and it is sent verbatim — the
  /// server checks it too, because a client is not where an irreversible
  /// decision gets validated.
  Future<Map<String, Object?>> delete({required String confirmation}) async {
    final body = await api.post('/v1/account/delete', body: {'confirm': confirmation});
    return (body['deleted'] as Map<Object?, Object?>? ?? const {})
        .map((k, v) => MapEntry(k.toString(), v));
  }
}

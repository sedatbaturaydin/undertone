import type { useRouter } from 'expo-router';

/**
 * Geri git; gidilecek yer yoksa köke dön.
 *
 * Çıplak `router.back()` yığın BOŞKEN "The action 'GO_BACK' was not handled by
 * any navigator" hatası veriyor ve geri oku hiçbir şey yapmıyor. Yığın, ekrana
 * içeriden gelinmediğinde boş oluyor: web'de doğrudan URL ya da sayfa yenileme,
 * native'de derin bağlantı (`undertone://` şeması app.json'da tanımlı) ve
 * bildirimle açılış. Yani bu, web'e özgü bir kenar durum değil.
 *
 * Kök varsayılan: uygulamanın tek giriş ekranı orası ve her zaman geçerli.
 * `replace` kullanılıyor, `push` değil — geri oku geçmişe yeni kayıt EKLEMEMELİ,
 * yoksa kullanıcı aynı ekranlar arasında ileri geri sıkışır.
 */
export function goBackOr(
  router: ReturnType<typeof useRouter>,
  fallback: Parameters<ReturnType<typeof useRouter>['replace']>[0] = '/',
): void {
  if (router.canGoBack()) {
    router.back();
    return;
  }
  router.replace(fallback);
}

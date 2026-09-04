/**
 * Türkçe sözlük. **Şeklin tek kaynağı bu dosya**: `en.ts` kendini `typeof tr`
 * ile tipliyor, yani eksik ya da fazla bir anahtar derlemede hata veriyor.
 * `TxKey` birleşimi de buradan türüyor (bkz. `lib/i18n.tsx`).
 *
 * Ses küçük harf: etiketler, başlıklar ve düğmeler küçük ("playlist oluştur",
 * "ne hissediyorsun?"), gövde cümleleri normal yazımda. Bu bir marka kararı
 * (`DESIGN.md` §5), çeviride de korunuyor.
 *
 * `as const` YOK ve olmamalı: değerler `string` kalmalı ki `en` aynı şekli
 * farklı metinlerle doldurabilsin.
 *
 * Çoğul biçim (`{ one, other }`) yalnızca İngilizce'nin sayı uyumu gerektirdiği
 * yerlerde var. Türkçe'de sayıdan sonra çoğul eki gelmiyor, o yüzden iki
 * kategori de aynı metni taşıyor: kopya değil, dilin kuralı.
 */

const tr = {
  common: {
    cancel: 'vazgeç',
    unknown: 'bilinmiyor',
  },

  a11y: {
    back: 'Geri',
    settings: 'Ayarlar (Spotify %{status})',
    archive: 'Arşiv',
    report: 'Dinleme raporu',
    playlistMenu: 'Playlist menüsü',
    deletePlaylist: "Playlist'i sil",
    liked: 'Beğendim',
    disliked: 'Beğenmedim',
    trackFeedback: '%{track} için geri bildirim',
    suggestionChip: '%{phrase} ifadesini isteğe ekle',
    generating: 'Playlist üretiliyor',
    regenerateNote: 'yeniden üretme notu',
  },

  locale: {
    system: 'Sistem',
    tr: 'Türkçe',
    en: 'English',
  },

  theme: {
    system: 'Sistem',
    light: 'Açık',
    dark: 'Koyu',
  },

  units: {
    songs: { one: '%{count} şarkı', other: '%{count} şarkı' },
    credits: { one: '%{count} kredi', other: '%{count} kredi' },
    playlists: { one: '%{count} playlist', other: '%{count} playlist' },
  },

  time: {
    justNow: 'az önce',
    minutes: { one: '%{count} dk önce', other: '%{count} dk önce' },
    hours: { one: '%{count} saat önce', other: '%{count} saat önce' },
    days: { one: '%{count} gün önce', other: '%{count} gün önce' },
    months: { one: '%{count} ay önce', other: '%{count} ay önce' },
    years: { one: '%{count} yıl önce', other: '%{count} yıl önce' },
  },

  duration: {
    minutes: '%{minutes} dk',
    hoursMinutes: '%{hours} sa %{minutes} dk',
  },

  date: {
    dayMonth: '%{day} %{month}',
    dayMonthYear: '%{day} %{month} %{year}',
    months: {
      january: 'Ocak',
      february: 'Şubat',
      march: 'Mart',
      april: 'Nisan',
      may: 'Mayıs',
      june: 'Haziran',
      july: 'Temmuz',
      august: 'Ağustos',
      september: 'Eylül',
      october: 'Ekim',
      november: 'Kasım',
      december: 'Aralık',
    },
  },

  login: {
    subtitle: 'Dinlediklerini ve o anki ruh hâlini birleştiren kişisel playlistler.',
    email: 'E-posta',
    password: 'Şifre',
    signIn: 'giriş yap',
    signUp: 'hesap oluştur',
    toSignUp: 'hesabın yok mu? kayıt ol',
    toSignIn: 'hesabın var mı? giriş yap',
    supabaseMissing: 'Supabase yapılandırılmamış. apps/mobile/.env dosyasını oluştur.',
    emailRequired: 'E-posta gerekli',
    emailInvalid: 'Geçerli bir e-posta gir',
    passwordRequired: 'Şifre gerekli',
    passwordShort: 'Şifre en az 8 karakter olmalı',
  },

  authErrors: {
    invalidCredentials: 'E-posta veya şifre hatalı.',
    emailNotConfirmed: 'E-posta adresin henüz doğrulanmamış.',
    userExists: 'Bu e-posta ile bir hesap zaten var. Giriş yapmayı dene.',
    weakPassword: 'Şifre çok zayıf. En az 8 karakter kullan.',
    rateLimit: 'Çok fazla deneme yaptın. Biraz bekleyip tekrar dene.',
    validationFailed: 'Girdiğin bilgileri kontrol et.',
    unknown: 'Bilinmeyen bir hata oluştu.',
  },

  home: {
    heading: 'ne hissediyorsun?',
    placeholder: 'Bugün nasıl bir şey dinlemek istiyorsun?\nBirkaç kelime yeter.',
    cta: 'playlist oluştur',
    note: 'Son 4 haftalık dinleme geçmişiyle harmanlanır',
    createFailed: 'Playlist üretilemedi. Bağlantını kontrol edip tekrar dene.',
    outOfCredits: 'Kredin bitti. %{date} tarihinde %{amount} kredi yenilenecek.',
    outOfCreditsShort: 'Kredin bitti. %{date} tarihinde yenilenecek.',
    outOfCreditsNoDate: 'Kredin bitti. Yenileme tarihinde yenilenecek.',
    suggestions: {
      nightWalk: 'gece yürüyüşü',
      unknownSongs: 'tanımadığım şarkılar',
      buildsUp: 'sonlara doğru yoğunlaşan',
      sundayMorning: 'pazar sabahı',
    },
    spotifyStatus: {
      checking: 'kontrol ediliyor',
      notConfigured: 'yapılandırılmamış',
      connected: 'bağlı',
      disconnected: 'bağlı değil',
    },
  },

  generating: {
    overline: 'Üretiliyor',
    matching: 'Ruh hâli eşleştiriliyor',
    comparing: {
      one: 'Dinleme geçmişindeki %{count} şarkı bu ruh hâliyle karşılaştırılıyor',
      other: 'Dinleme geçmişindeki %{count} şarkı bu ruh hâliyle karşılaştırılıyor',
    },
    stages: {
      reading: 'isteğin okunuyor',
      artists: 'sanatçılar seçiliyor',
      tracks: 'şarkılar toplanıyor',
      ordering: 'liste sıralanıyor',
    },
  },

  result: {
    fromYourRequest: 'isteğinden üretildi',
    loading: 'playlist yükleniyor',
    loadFailed: 'Playlist yüklenemedi. Bağlantını kontrol edip tekrar dene.',
    deleteConfirmTitle: 'Playlist silinsin mi?',
    deleteConfirmBody:
      "Bu playlist uygulamadan silinecek. Spotify'a aktardıysan oradaki kopyası durur.",
    deleteConfirmYes: 'Sil',
    delete: "playlist'i sil",
    deleting: 'siliniyor…',
    deleteFailed: 'Silinemedi, tekrar dene.',
    sendToSpotify: 'Spotify’a gönder',
    updateOnSpotify: 'Spotify’da güncelle',
    regenerate: 'yeniden üret',
    regenerateFailed: 'Yeniden üretilemedi. Bağlantını kontrol edip tekrar dene.',
    howWasIt: 'bu liste nasıldı?',
    feedbackFailed: 'Geri bildirim kaydedilemedi, tekrar dene.',
    trackFeedbackFailed: 'Parça geri bildirimi kaydedilemedi, tekrar dene.',
    notOnSpotify: 'Bu liste henüz Spotify’da yok',
    copyOnSpotify: 'Spotify’da bir kopyası var',
    stub: "Taslak sonuç: gerçek öneri motoru Faz 5'te.",
    connectHint: 'Spotify’a aktarmak için hesabını Ayarlar > Entegrasyonlar’dan bağla.',
    thisPlaylist: 'bu liste',
    retryBadge: {
      familiar: 'daha tanıdık olarak yeniden üretildi',
      discovery: 'daha keşif odaklı olarak yeniden üretildi',
      energetic: 'daha enerjik olarak yeniden üretildi',
      darker: 'daha karanlık olarak yeniden üretildi',
    },
    exportErrors: {
      forbidden: 'Spotify bu işleme izin vermiyor. Tekrar denemek işe yaramaz.',
      notConnected: 'Spotify hesabını Ayarlar > Entegrasyonlar’dan bağla.',
      noMatches: 'Bu playlist’teki hiçbir parça Spotify’da bulunamadı.',
      unavailable: 'Spotify şu anda yanıt vermiyor, sonra tekrar dene.',
      generic: 'Aktarma başarısız oldu.',
    },
  },

  export: {
    title: 'Spotify’a gönderildi',
    body: '%{songs} “%{playlist}” listesine yazıldı. Buradan yaptığın her yenileme oradaki listeyi de değiştirir.',
    open: 'Spotify’da aç',
    backToArchive: 'arşive dön',
    skipped: {
      one: '%{count} şarkı Spotify’da bulunamadı',
      other: '%{count} şarkı Spotify’da bulunamadı',
    },
    skipReasons: {
      noMatch: 'katalogda bulunamadı',
      lowConfidence: 'eşleşme güvenilir değil',
      deadline: 'süre doldu, denenmedi',
      providerError: 'Spotify yanıt vermedi',
    },
    publicWarning:
      'Spotify playlist’i herkese açık oluşturuyor. Gizlemek için Spotify uygulamasında playlist’e uzun bas, sonra “Gizli yap”.',
  },

  archive: {
    title: 'Arşiv',
    loading: 'arşiv yükleniyor',
    loadFailed: 'Arşiv yüklenemedi. Bağlantını kontrol edip tekrar dene.',
    empty:
      'Henüz üretim yok. Ana ekranda nasıl bir şey dinlemek istediğini yaz, ilk listen buraya düşecek.',
    delete: 'sil',
    deleteFailed: 'Silinemedi, tekrar dene.',
  },

  report: {
    period: 'Son dört hafta',
    loading: 'rapor hazırlanıyor',
    needSpotify: 'rapor için spotify bağlantısı gerekiyor.',
    connectSpotify: 'spotify’ı bağla',
    failed: 'rapor alınamadı, sonra tekrar dene.',
    noData: 'henüz yeterli dinleme verisi yok. birkaç gün dinledikten sonra buraya dön.',
    share: 'paylaş',
    shareDialogTitle: 'raporu paylaş',
    shareUnavailable: 'bu cihazda paylaşım açık değil.',
    shareFailed: 'kare üretilemedi, tekrar dene.',
    cardFooter: 'undertone · son dört hafta',
    phrasesPrefix: 'bu dönem',
    /**
     * Türkçe'de ifade cümlenin sonunda bir ek istiyor ("... nostaljik pop'du");
     * İngilizce'de ek yok, orada bu boş kalıyor ve satır hiç çizilmiyor.
     */
    phrasesSuffix: '’di',
    tagTitle: {
      genre: 'Bu dönemde çok',
      mood: 'Ruh hâli',
    },
    sections: {
      genres: 'Türler',
      moods: 'Ruh hâli',
      artist: 'Sanatçı',
      track: 'Şarkı',
      topArtists: 'İlk beş sanatçı',
      topTracks: 'İlk beş şarkı',
    },
  },

  feedback: {
    up: 'beğendim',
    down: 'beğenmedim',
    lessArtist: 'bu sanatçıdan daha az öner',
    whyNot: 'neden beğenmedin?',
    skipReason: 'sebep belirtmeden geç',
    reasons: {
      wrongStance: 'isteğime uymadı',
      wrongTrack: 'sanatçı doğru, şarkı yanlış',
      tooFamiliar: 'bunu zaten dinliyorum',
      tooRandom: 'alakasız geldi',
      notForMe: 'sadece sevmedim',
    },
  },

  regenerate: {
    title: 'nasıl yeniden üretelim?',
    subtitle: 'aynı istek, farklı bir yorum, her seçenek 1 kredi',
    noteLabel: 'ya da kendin tarif et',
    notePlaceholder: 'örn. daha az gitar olsun',
    noteCta: 'bu notla yeniden üret',
    options: {
      familiar: { label: 'daha tanıdık', hint: 'bildiğin sulara yakın' },
      discovery: { label: 'daha keşif odaklı', hint: 'hiç duymadıkların' },
      energetic: { label: 'daha enerjik', hint: 'temposu yüksek' },
      darker: { label: 'daha karanlık', hint: 'daha loş bir ton' },
    },
  },

  settings: {
    title: 'Ayarlar',
    loading: 'ayarlar yükleniyor',
    account: 'hesap',
    emailUnknown: 'e-posta bilinmiyor',
    memberSince: 'Üyelik: %{date}',
    spotify: 'Spotify',
    notConfigured: 'Spotify entegrasyonu bu sunucuda yapılandırılmamış.',
    connectedAs: 'Bağlı: %{user}',
    revokeHint:
      'Uygulamanın Spotify yetkisini tamamen kaldırmak için Spotify hesap ayarlarını da kullanabilirsin.',
    openSpotifySettings: 'Spotify hesap ayarlarını aç',
    listeningData: 'dinleme verilerin',
    lastSync: 'Son senkron: %{date}',
    neverSynced: 'Henüz senkron yapılmadı.',
    refresh: 'verileri yenile',
    refreshFailed: 'Yenilenemedi, tekrar dene.',
    topArtists: 'en çok dinlediğin sanatçılar',
    topTracks: 'en çok dinlediğin şarkılar',
    recentPlays: 'Son %{count} dinleme kaydedildi.',
    tasteProfile: 'zevk profilin',
    tasteProfilePending: 'Sanatçıların türleri hazırlanıyor; birkaç dakika sürebilir.',
    enrichment: {
      base: '%{enriched} / %{total} sanatçı işlendi',
      pending: ', %{count} sırada',
      failed: ', %{count} bulunamadı',
    },
    disconnect: 'bağlantıyı kaldır',
    disconnectFailed: 'Kaldırılamadı, tekrar dene.',
    connectIntro:
      'Playlist üretebilmek için Spotify hesabını bağlaman gerekiyor. Uygulama şu izinleri isteyecek:',
    connect: 'Spotify hesabını bağla',
    connectFailed: 'Bağlanamadı, tekrar dene.',
    appearance: 'görünüm',
    language: 'dil',
    privacy: 'veri ve gizlilik',
    storedData: {
      profile: 'Spotify dinleme geçmişinden türettiğimiz zevk profilin',
      playlists: 'Ürettiğin playlist’ler ve hangi istekle üretildikleri',
      feedback: 'Playlist ve parçalara verdiğin geri bildirimler',
    },
    signOut: 'çıkış yap',
    signingOut: 'çıkılıyor…',
    signOutFailed: 'Çıkış yapılamadı, tekrar dene.',
    scopes: {
      email: 'Spotify hesabının e-posta adresi',
      top: 'En çok dinlediğin şarkı ve sanatçılar',
      recent: 'Son dinlediklerin',
      library: 'Kaydettiğin şarkılar',
      publicPlaylist: 'Senin adına herkese açık playlist oluşturma',
      privatePlaylist: 'Senin adına gizli playlist oluşturma',
    },
  },

  deleteAccount: {
    trigger: 'hesabı sil',
    deleting: 'hesabın siliniyor…',
    confirmTitle: 'hesabın kalıcı olarak silinsin mi?',
    whatGoesUnknown: 'Ürettiğin playlist’ler, dinleme profilin ve geri bildirimlerin silinecek.',
    whatGoes: '%{playlists}, dinleme profilin ve geri bildirimlerin silinecek.',
    spotifyStays:
      'Spotify’a gönderdiğin listeler Spotify hesabında kalır. Bu işlem geri alınamaz.',
    confirmYes: 'evet, hesabımı sil',
    failed: 'Hesap silinemedi, tekrar dene.',
    partial:
      'Verilerin silindi ama giriş kaydın kaldı. Çıkış yapıldı; kaydın tamamen silinmesi için bize yaz.',
  },

  spotify: {
    cancelled: 'Spotify bağlantısı iptal edildi',
    verifierFailed: 'PKCE verifier üretilemedi',
  },

  /**
   * Ontology etiketleri (`packages/domain-data/music_ontology.v2.json`).
   * Sunucudan geliyorlar, yani anahtar DİNAMİK: `tagLabel()` bakıyor ve listede
   * olmayan etiket ham hâliyle gösteriliyor (ontology büyüdüğünde ekran boş
   * kalmasın). İngilizce sözlükte çoğu tür adı zaten İngilizce.
   */
  tags: {
    indie_folk: 'indie folk',
    folk: 'folk',
    slowcore: 'slowcore',
    shoegaze: 'shoegaze',
    dream_pop: 'dream pop',
    indie_rock: 'indie rock',
    indie_pop: 'indie pop',
    alternative: 'alternatif',
    art_rock: 'art rock',
    psychedelic_rock: 'psychedelic rock',
    progressive_rock: 'progressive rock',
    grunge: 'grunge',
    punk: 'punk',
    metal: 'metal',
    hard_rock: 'hard rock',
    rock: 'rock',
    pop: 'pop',
    synth_pop: 'synth pop',
    electronic: 'elektronik',
    house: 'house',
    ambient: 'ambient',
    lo_fi: 'lo-fi',
    hip_hop: 'hip hop',
    rnb: 'R&B',
    soul: 'soul',
    funk: 'funk',
    jazz: 'jazz',
    blues: 'blues',
    country: 'country',
    classical: 'klasik',
    melancholic: 'melankolik',
    hopeful: 'umutlu',
    intimate: 'içten',
    dark: 'karanlık',
    uplifting: 'moral veren',
    aggressive: 'sert',
    dreamy: 'rüyalı',
    nostalgic: 'nostaljik',
    romantic: 'romantik',
    tense: 'gergin',
    calm: 'sakin',
    mellow: 'yumuşak',
    driving: 'sürükleyici',
    energetic: 'enerjik',
    intense: 'yoğun',
  },
};

export default tr;

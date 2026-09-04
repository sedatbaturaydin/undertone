/**
 * English dictionary.
 *
 * Typed as `typeof tr`, so a missing or extra key is a compile error: a screen
 * cannot ship half translated.
 *
 * The interface voice is lowercase (see `DESIGN.md` §5) and that is kept here:
 * labels, headings and buttons are lowercase, body sentences use normal
 * capitalisation. The suggestion chips stay lowercase even where English would
 * capitalise ("sunday morning") because they are fragments the user drops into
 * their own sentence, and the row of chips has to read as one voice.
 *
 * Plural forms exist where English needs number agreement. Turkish does not
 * agree after a numeral, so the Turkish file repeats the same string in both
 * categories; here the two differ.
 */

import type tr from './tr';

const en: typeof tr = {
  common: {
    cancel: 'cancel',
    unknown: 'unknown',
  },

  a11y: {
    back: 'Back',
    settings: 'Settings (Spotify %{status})',
    archive: 'Archive',
    report: 'Listening report',
    playlistMenu: 'Playlist menu',
    deletePlaylist: 'Delete playlist',
    liked: 'Liked',
    disliked: 'Disliked',
    trackFeedback: 'Feedback for %{track}',
    suggestionChip: 'Add the phrase %{phrase} to your request',
    generating: 'Generating playlist',
    regenerateNote: 'regeneration note',
  },

  locale: {
    system: 'System',
    tr: 'Türkçe',
    en: 'English',
  },

  theme: {
    system: 'System',
    light: 'Light',
    dark: 'Dark',
  },

  units: {
    songs: { one: '%{count} song', other: '%{count} songs' },
    credits: { one: '%{count} credit', other: '%{count} credits' },
    playlists: { one: '%{count} playlist', other: '%{count} playlists' },
  },

  time: {
    justNow: 'just now',
    minutes: { one: '%{count} minute ago', other: '%{count} minutes ago' },
    hours: { one: '%{count} hour ago', other: '%{count} hours ago' },
    days: { one: '%{count} day ago', other: '%{count} days ago' },
    months: { one: '%{count} month ago', other: '%{count} months ago' },
    years: { one: '%{count} year ago', other: '%{count} years ago' },
  },

  duration: {
    minutes: '%{minutes} min',
    hoursMinutes: '%{hours} hr %{minutes} min',
  },

  date: {
    // Sıra Türkçe'nin tersi: "September 1", "1 Eylül" değil.
    dayMonth: '%{month} %{day}',
    dayMonthYear: '%{month} %{day}, %{year}',
    months: {
      january: 'January',
      february: 'February',
      march: 'March',
      april: 'April',
      may: 'May',
      june: 'June',
      july: 'July',
      august: 'August',
      september: 'September',
      october: 'October',
      november: 'November',
      december: 'December',
    },
  },

  login: {
    subtitle: 'Personal playlists from what you listen to and how you feel right now.',
    email: 'Email',
    password: 'Password',
    signIn: 'sign in',
    signUp: 'create account',
    toSignUp: 'no account yet? sign up',
    toSignIn: 'already have an account? sign in',
    supabaseMissing: 'Supabase is not configured. Create the apps/mobile/.env file.',
    emailRequired: 'Email is required',
    emailInvalid: 'Enter a valid email',
    passwordRequired: 'Password is required',
    passwordShort: 'Password must be at least 8 characters',
  },

  authErrors: {
    invalidCredentials: 'Wrong email or password.',
    emailNotConfirmed: 'Your email address is not confirmed yet.',
    userExists: 'An account with this email already exists. Try signing in.',
    weakPassword: 'That password is too weak. Use at least 8 characters.',
    rateLimit: 'Too many attempts. Wait a bit and try again.',
    validationFailed: 'Check the details you entered.',
    unknown: 'Something went wrong.',
  },

  home: {
    heading: 'what are you feeling?',
    placeholder: 'What do you feel like listening to today?\nA few words is enough.',
    cta: 'create playlist',
    note: 'Blended with your last 4 weeks of listening',
    createFailed: 'Could not generate the playlist. Check your connection and try again.',
    outOfCredits: 'You are out of credits. %{amount} credits arrive on %{date}.',
    outOfCreditsShort: 'You are out of credits. They renew on %{date}.',
    outOfCreditsNoDate: 'You are out of credits. They renew on your next refresh date.',
    suggestions: {
      nightWalk: 'a night walk',
      unknownSongs: "songs I don't know",
      buildsUp: 'building toward the end',
      sundayMorning: 'sunday morning',
    },
    spotifyStatus: {
      checking: 'checking',
      notConfigured: 'not configured',
      connected: 'connected',
      disconnected: 'not connected',
    },
  },

  generating: {
    overline: 'Generating',
    matching: 'Matching the mood',
    comparing: {
      one: 'Comparing %{count} song from your listening history with this mood',
      other: 'Comparing %{count} songs from your listening history with this mood',
    },
    stages: {
      reading: 'reading your request',
      artists: 'choosing artists',
      tracks: 'gathering songs',
      ordering: 'ordering the list',
    },
  },

  result: {
    fromYourRequest: 'from your request',
    loading: 'loading playlist',
    loadFailed: 'Could not load the playlist. Check your connection and try again.',
    deleteConfirmTitle: 'Delete this playlist?',
    deleteConfirmBody:
      'This playlist will be removed from the app. If you sent it to Spotify, the copy there stays.',
    deleteConfirmYes: 'Delete',
    delete: 'delete playlist',
    deleting: 'deleting…',
    deleteFailed: 'Could not delete it, try again.',
    sendToSpotify: 'send to Spotify',
    updateOnSpotify: 'update on Spotify',
    regenerate: 'regenerate',
    regenerateFailed: 'Could not regenerate. Check your connection and try again.',
    howWasIt: 'how was this list?',
    feedbackFailed: 'Could not save your feedback, try again.',
    trackFeedbackFailed: 'Could not save the track feedback, try again.',
    notOnSpotify: 'This list is not on Spotify yet',
    copyOnSpotify: 'A copy of this list lives on Spotify',
    stub: 'Draft result: the real recommendation engine arrives in phase 5.',
    connectHint: 'To send this to Spotify, connect your account in Settings > Integrations.',
    thisPlaylist: 'this list',
    retryBadge: {
      familiar: 'regenerated as more familiar',
      discovery: 'regenerated with more discovery',
      energetic: 'regenerated as more energetic',
      darker: 'regenerated as darker',
    },
    exportErrors: {
      forbidden: 'Spotify does not allow this. Trying again will not help.',
      notConnected: 'Connect your Spotify account in Settings > Integrations.',
      noMatches: 'None of the tracks in this playlist were found on Spotify.',
      unavailable: 'Spotify is not responding right now, try again later.',
      generic: 'The transfer failed.',
    },
  },

  export: {
    title: 'sent to Spotify',
    body: '%{songs} written to “%{playlist}”. Every refresh you make here changes that list too.',
    open: 'open in Spotify',
    backToArchive: 'back to archive',
    skipped: {
      one: "%{count} song wasn't found on Spotify",
      other: "%{count} songs weren't found on Spotify",
    },
    skipReasons: {
      noMatch: 'not in the catalogue',
      lowConfidence: 'the match is not reliable',
      deadline: 'ran out of time, not attempted',
      providerError: 'Spotify did not respond',
    },
    publicWarning:
      'Spotify creates the playlist as public. To hide it, press and hold the playlist in the Spotify app, then choose “Make private”.',
  },

  archive: {
    title: 'Archive',
    loading: 'loading archive',
    loadFailed: 'Could not load the archive. Check your connection and try again.',
    empty:
      'Nothing generated yet. Write what you feel like listening to on the home screen and your first list will land here.',
    delete: 'delete',
    deleteFailed: 'Could not delete it, try again.',
  },

  report: {
    period: 'Last four weeks',
    loading: 'preparing your report',
    needSpotify: 'the report needs a spotify connection.',
    connectSpotify: 'connect spotify',
    failed: 'could not load the report, try again later.',
    noData: 'not enough listening data yet. come back after a few days of listening.',
    share: 'share',
    shareDialogTitle: 'share the report',
    shareUnavailable: 'sharing is not available on this device.',
    shareFailed: 'could not render the image, try again.',
    cardFooter: 'undertone · last four weeks',
    phrasesPrefix: 'this stretch was',
    // Türkçe'de cümle bir ekle kapanıyor; İngilizce'de ek yok, satır hiç çizilmiyor.
    phrasesSuffix: '',
    tagTitle: {
      genre: 'You leaned on',
      mood: 'The mood',
    },
    sections: {
      genres: 'Genres',
      moods: 'Mood',
      artist: 'Artist',
      track: 'Song',
      topArtists: 'Top five artists',
      topTracks: 'Top five songs',
    },
  },

  feedback: {
    up: 'liked it',
    down: "didn't like it",
    lessArtist: 'suggest less of this artist',
    whyNot: "what didn't work?",
    skipReason: 'skip without a reason',
    reasons: {
      wrongStance: "didn't match my request",
      wrongTrack: 'right artist, wrong song',
      tooFamiliar: 'I already listen to this',
      tooRandom: 'felt unrelated',
      notForMe: "just didn't like it",
    },
  },

  regenerate: {
    title: 'how should we redo it?',
    subtitle: 'same request, a different reading, 1 credit per option',
    noteLabel: 'or describe it yourself',
    notePlaceholder: 'e.g. less guitar',
    noteCta: 'regenerate with this note',
    options: {
      familiar: { label: 'more familiar', hint: 'close to waters you know' },
      discovery: { label: 'more discovery', hint: 'things you have never heard' },
      energetic: { label: 'more energetic', hint: 'higher tempo' },
      darker: { label: 'darker', hint: 'a dimmer tone' },
    },
  },

  settings: {
    title: 'Settings',
    loading: 'loading settings',
    account: 'account',
    emailUnknown: 'email unknown',
    memberSince: 'Member since %{date}',
    spotify: 'Spotify',
    notConfigured: 'The Spotify integration is not configured on this server.',
    connectedAs: 'Connected: %{user}',
    revokeHint:
      "You can also use your Spotify account settings to revoke the app's access entirely.",
    openSpotifySettings: 'Open Spotify account settings',
    listeningData: 'your listening data',
    lastSync: 'Last sync: %{date}',
    neverSynced: 'Not synced yet.',
    refresh: 'refresh data',
    refreshFailed: 'Could not refresh, try again.',
    topArtists: 'artists you listen to most',
    topTracks: 'songs you listen to most',
    recentPlays: 'Your last %{count} plays are stored.',
    tasteProfile: 'your taste profile',
    tasteProfilePending: 'Working out the genres of your artists; this can take a few minutes.',
    enrichment: {
      base: '%{enriched} of %{total} artists processed',
      pending: ', %{count} queued',
      failed: ', %{count} not found',
    },
    disconnect: 'disconnect',
    disconnectFailed: 'Could not disconnect, try again.',
    connectIntro:
      'To generate playlists you need to connect your Spotify account. The app will ask for these permissions:',
    connect: 'connect your Spotify account',
    connectFailed: 'Could not connect, try again.',
    appearance: 'appearance',
    language: 'language',
    privacy: 'data and privacy',
    storedData: {
      profile: 'the taste profile we derive from your Spotify listening history',
      playlists: 'the playlists you generated and the requests behind them',
      feedback: 'the feedback you gave on playlists and tracks',
    },
    signOut: 'sign out',
    signingOut: 'signing out…',
    signOutFailed: 'Could not sign out, try again.',
    scopes: {
      email: 'the email address on your Spotify account',
      top: 'the songs and artists you listen to most',
      recent: 'what you listened to recently',
      library: 'the songs you saved',
      publicPlaylist: 'creating public playlists on your behalf',
      privatePlaylist: 'creating private playlists on your behalf',
    },
  },

  deleteAccount: {
    trigger: 'delete account',
    deleting: 'deleting your account…',
    confirmTitle: 'delete your account permanently?',
    whatGoesUnknown:
      'The playlists you generated, your listening profile and your feedback will be deleted.',
    whatGoes: '%{playlists}, your listening profile and your feedback will be deleted.',
    spotifyStays:
      'Lists you sent to Spotify stay in your Spotify account. This cannot be undone.',
    confirmYes: 'yes, delete my account',
    failed: 'Could not delete the account, try again.',
    partial:
      'Your data was deleted but your sign-in record remains. You have been signed out; write to us to have the record removed completely.',
  },

  spotify: {
    cancelled: 'Spotify connection cancelled',
    verifierFailed: 'Could not generate the PKCE verifier',
  },

  tags: {
    indie_folk: 'indie folk',
    folk: 'folk',
    slowcore: 'slowcore',
    shoegaze: 'shoegaze',
    dream_pop: 'dream pop',
    indie_rock: 'indie rock',
    indie_pop: 'indie pop',
    alternative: 'alternative',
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
    electronic: 'electronic',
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
    classical: 'classical',
    melancholic: 'melancholic',
    hopeful: 'hopeful',
    intimate: 'intimate',
    dark: 'dark',
    uplifting: 'uplifting',
    aggressive: 'aggressive',
    dreamy: 'dreamy',
    nostalgic: 'nostalgic',
    romantic: 'romantic',
    tense: 'tense',
    calm: 'calm',
    mellow: 'mellow',
    driving: 'driving',
    energetic: 'energetic',
    intense: 'intense',
  },
};

export default en;

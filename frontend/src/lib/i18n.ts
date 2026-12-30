/** Interface language of the Listener page: the browser language, English as the fallback (AK-20). */
export type Lang = 'de' | 'en'

export const SUPPORTED: Lang[] = ['de', 'en']

export function pickLanguage(preferred: readonly string[] | undefined): Lang {
  for (const tag of preferred ?? []) {
    const base = tag.toLowerCase().split('-')[0]
    if ((SUPPORTED as string[]).includes(base)) return base as Lang
  }
  return 'en'
}

export const messages = {
  de: {
    chooseLanguage: 'Sprache wählen',
    loading: 'Lade …',
    noSession: 'Die Session hat noch nicht begonnen.',
    noSessionLine: 'Die Seite aktualisiert sich von selbst, sobald es losgeht.',
    loadFailed: 'Die Session ist gerade nicht erreichbar.',
    retry: 'Erneut versuchen',
    unsupported:
      'Dieser Browser kann den Ton nicht abspielen. Bitte die Seite in einem aktuellen Browser öffnen (Safari, Chrome, Firefox).',
    headphones: 'Bitte Kopfhörer benutzen.',
    start: 'Übersetzung hören',
    stop: 'Übersetzung stoppen',
    changeLanguage: 'Sprache wechseln',
    statusLabel: 'Status',
    connecting: 'Verbinde …',
    live: 'Live',
    original: 'Originalton',
    originalLine: 'Die Übersetzung ist unterbrochen. Es läuft der Originalton.',
    sameLanguageLine: 'Der Speaker spricht gerade diese Sprache. Du hörst den Originalton.',
    lost: 'Verbindung verloren',
    lostLine: 'Neuer Versuch läuft automatisch.',
    ended: 'Die Session ist beendet',
    endedLine: 'Danke fürs Zuhören.',
    notListening: 'Gestoppt',
  },
  en: {
    chooseLanguage: 'Choose your language',
    loading: 'Loading…',
    noSession: "The Session hasn't started yet.",
    noSessionLine: 'This page updates by itself as soon as it starts.',
    loadFailed: 'The Session cannot be reached right now.',
    retry: 'Try again',
    unsupported:
      'This browser cannot play the audio. Please open the page in a current browser (Safari, Chrome, Firefox).',
    headphones: 'Please use headphones.',
    start: 'Start listening',
    stop: 'Stop listening',
    changeLanguage: 'Change language',
    statusLabel: 'Status',
    connecting: 'Connecting…',
    live: 'Live',
    original: 'Original audio',
    originalLine: 'The translation is interrupted. You are hearing the original audio.',
    sameLanguageLine: 'The Speaker is speaking this language right now. You are hearing the original audio.',
    lost: 'Connection lost',
    lostLine: 'Trying again automatically.',
    ended: 'The Session has ended',
    endedLine: 'Thank you for listening.',
    notListening: 'Stopped',
  },
} satisfies Record<Lang, Record<string, string>>

export type Messages = (typeof messages)['en']

export interface AuthIllustrationProps {
  className?: string;
}

/** Decorative night-scene mark (moon, hills, stars) for the auth hero panel. Monochrome via `currentColor` so it inherits the panel's text color. */
export function AuthIllustration({ className }: AuthIllustrationProps): React.ReactElement {
  return (
    <svg viewBox="0 0 320 220" fill="none" className={className} aria-hidden="true">
      <circle cx="160" cy="88" r="72" fill="currentColor" fillOpacity="0.12" />

      <circle cx="42" cy="32" r="2" fill="currentColor" fillOpacity="0.6" />
      <circle cx="94" cy="16" r="1.5" fill="currentColor" fillOpacity="0.5" />
      <circle cx="252" cy="26" r="2" fill="currentColor" fillOpacity="0.6" />
      <circle cx="284" cy="58" r="1.5" fill="currentColor" fillOpacity="0.4" />
      <circle cx="204" cy="12" r="1.5" fill="currentColor" fillOpacity="0.5" />
      <circle cx="20" cy="70" r="1.5" fill="currentColor" fillOpacity="0.4" />

      <line x1="58" y1="22" x2="90" y2="8" stroke="currentColor" strokeOpacity="0.5" strokeWidth="2" strokeLinecap="round" />
      <line x1="232" y1="16" x2="264" y2="4" stroke="currentColor" strokeOpacity="0.5" strokeWidth="2" strokeLinecap="round" />
      <line x1="150" y1="6" x2="176" y2="0" stroke="currentColor" strokeOpacity="0.4" strokeWidth="2" strokeLinecap="round" />

      <circle cx="160" cy="84" r="38" fill="currentColor" fillOpacity="0.95" />

      <path
        d="M0 162 Q60 122 120 156 T240 150 T320 166 V220 H0 Z"
        fill="currentColor"
        fillOpacity="0.35"
      />
      <path
        d="M0 186 Q80 150 160 180 T320 180 V220 H0 Z"
        fill="currentColor"
        fillOpacity="0.6"
      />
    </svg>
  );
}

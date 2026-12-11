/** 「記録に残さない」を表す記号（斜線の入った目）。 */
export function SecretIcon({ size = 17 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 17 17" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M1.8 8.5S4.3 4 8.5 4s6.7 4.5 6.7 4.5S12.7 13 8.5 13 1.8 8.5 1.8 8.5z" />
      <circle cx="8.5" cy="8.5" r="2" />
      <path d="M3 14 14 3" />
    </svg>
  );
}

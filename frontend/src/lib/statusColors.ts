// Ag-Grid cellStyle·차트처럼 Tailwind 클래스를 쓸 수 없는 곳에서 쓰는 색.
// 값은 tailwind.config.js의 status·ds 토큰과 같게 유지할 것.
export const STATUS_COLOR = {
  ok: '#047857',
  okBg: '#ecfdf5',
  warn: '#b45309',
  warnBg: '#fffbeb',
  danger: '#b42318',
  dangerBg: '#fef3f2',
  info: '#005bc4',
  infoBg: '#eff6ff',
  stripeBg: '#f7f9fb', // ds-surface — 묶음 줄무늬 배경
} as const

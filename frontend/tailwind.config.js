/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      // 기본 투명도 단계(5 간격)에 없는 값 — 코드가 /3·/4·/8·/12를 쓰는데 클래스가 생성되지 않아
      // 불투명 기본색으로 그려지고 있었다 (예: divide-ds-outline-variant/8이 진한 회색 선)
      opacity: { 3: '0.03', 4: '0.04', 8: '0.08', 12: '0.12' },
      fontFamily: {
        sans: ['Pretendard', 'Inter', 'system-ui', 'sans-serif'],
        headline: ['Manrope', 'Pretendard', 'sans-serif'],
        body: ['Pretendard', 'Inter', 'sans-serif'],
        label: ['Pretendard', 'Inter', 'sans-serif'],
        mono: ['JetBrains Mono', 'Fira Code', 'monospace'],
      },
      fontSize: {
        // 앱 전역에서 쓰이던 임의값(text-[Npx])을 명명된 스케일로 치환.
        // 값은 그대로 두고 line-height는 지정하지 않아(문자열 값) 기존 동작과 동일.
        9: '9px',
        10: '10px',
        11: '11px',
        13: '13px',
      },
      colors: {
        // shadcn/ui CSS variable bridge (preserved for component compatibility)
        border: 'hsl(var(--border))',
        input: 'hsl(var(--input))',
        ring: 'hsl(var(--ring))',
        background: 'hsl(var(--background))',
        foreground: 'hsl(var(--foreground))',
        primary: {
          DEFAULT: 'hsl(var(--primary))',
          foreground: 'hsl(var(--primary-foreground))',
        },
        secondary: {
          DEFAULT: 'hsl(var(--secondary))',
          foreground: 'hsl(var(--secondary-foreground))',
        },
        destructive: {
          DEFAULT: 'hsl(var(--destructive))',
          foreground: 'hsl(var(--destructive-foreground))',
        },
        muted: {
          DEFAULT: 'hsl(var(--muted))',
          foreground: 'hsl(var(--muted-foreground))',
        },
        accent: {
          DEFAULT: 'hsl(var(--accent))',
          foreground: 'hsl(var(--accent-foreground))',
        },
        popover: {
          DEFAULT: 'hsl(var(--popover))',
          foreground: 'hsl(var(--popover-foreground))',
        },
        card: {
          DEFAULT: 'hsl(var(--card))',
          foreground: 'hsl(var(--card-foreground))',
        },
        // Precision Sentinel Design System — 실제로 쓰는 토큰만 둔다.
        // 강조색은 ds-tertiary(파랑) 하나. shadcn의 `primary`도 같은 파랑을 가리킨다.
        ds: {
          surface: '#f7f9fb',
          'surface-container': '#e8eff3',
          'surface-container-high': '#e1e9ee',
          'surface-container-low': '#f0f4f7',
          'surface-container-lowest': '#ffffff',
          'on-surface': '#2a3439',
          'on-surface-variant': '#566166',
          // 보조 텍스트 전용 실색 — 흰 배경 5.1:1, surface-container-low 4.6:1 (opacity 변형 대신 사용)
          'on-surface-muted': '#647075',
          // 중립 강조(라벨·보조 아이콘). 예전 이름 ds-primary는 shadcn primary(파랑)와 혼동돼 바꿈
          slate: '#565e74',
          'secondary-container': '#d5e3fd',
          tertiary: '#005bc4',
          'on-tertiary': '#f9f8ff',
          error: '#b42318',
          outline: '#717c82',
          'outline-variant': '#a9b4b9',
        },
        // 상태 의미 색 — 동기화·임계치·경보·편집모드 초안. 원시 팔레트(red/amber/emerald) 대신 이것을 쓴다.
        status: {
          ok: '#047857',
          'ok-bg': '#ecfdf5',
          'ok-line': '#a7f3d0',
          'ok-dot': '#10b981',
          warn: '#b45309',
          'warn-bg': '#fffbeb',
          'warn-line': '#fcd34d',
          'warn-dot': '#f59e0b',
          danger: '#b42318',
          'danger-bg': '#fef3f2',
          'danger-line': '#fecdca',
          info: '#005bc4',
          'info-bg': '#eff6ff',
          // 편집모드: 장비에 반영되지 않는 변경 계획
          draft: '#92400e',
          'draft-bg': '#fffbeb',
          'draft-line': '#f59e0b',
        },
      },
      spacing: {
        13: '3.25rem',
      },
      borderRadius: {
        // shadcn vars
        lg: 'var(--radius)',
        md: 'calc(var(--radius) - 2px)',
        sm: 'calc(var(--radius) - 4px)',
        // Design system
        xl: '0.5rem',
        '2xl': '0.75rem',
      },
      boxShadow: {
        ambient: '0 12px 32px rgba(42, 52, 57, 0.06)',
        'ambient-md': '0 8px 24px rgba(42, 52, 57, 0.08)',
        'ambient-sm': '0 4px 12px rgba(42, 52, 57, 0.05)',
        navbar: '0 1px 0 rgba(169, 180, 185, 0.15), 0 4px 16px rgba(42, 52, 57, 0.06)',
      },
    },
  },
  plugins: [require('tailwindcss-animate')],
}

import { cva } from "class-variance-authority"

export const buttonVariants = cva(
  "inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-lg font-medium ring-offset-background transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:pointer-events-none disabled:opacity-50 [&_svg]:pointer-events-none [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        default: "bg-primary text-primary-foreground hover:bg-primary/90",
        destructive:
          "bg-destructive text-destructive-foreground hover:bg-destructive/90",
        outline:
          "border border-input bg-background hover:bg-accent hover:text-accent-foreground",
        secondary:
          "bg-secondary text-secondary-foreground hover:bg-secondary/80",
        ghost: "hover:bg-accent hover:text-accent-foreground",
        link: "text-primary underline-offset-4 hover:underline",
        // Precision Sentinel 전용 — 기존 .btn-primary-gradient 인라인 스타일을 컴포넌트화
        gradient: "btn-primary-gradient text-white font-semibold shadow-sm hover:opacity-90",
        // Precision Sentinel 전용 — 카드형 아웃라인 버튼(갱신 등)을 컴포넌트화
        subtle:
          "bg-white text-ds-on-surface-variant border border-ds-outline-variant/10 shadow-sm hover:text-ds-on-surface hover:bg-ds-surface-container-low",
      },
      size: {
        // 크기 기준(모든 화면 공통): sm 28px · default 32px · lg 36px.
        // 화면에서 높이·여백·글자 크기를 직접 덮어쓰지 말고 이 세 단계 중에서 고를 것.
        sm: "h-7 px-2.5 text-xs [&_svg]:size-3.5",
        default: "h-8 px-3 text-13 [&_svg]:size-4",
        lg: "h-9 px-4 text-13 [&_svg]:size-4",
        icon: "h-8 w-8 [&_svg]:size-4",
        "icon-sm": "h-7 w-7 [&_svg]:size-3.5",
      },
    },
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  }
)

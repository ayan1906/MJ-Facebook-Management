export const EASE_SMOOTH = [0.22, 1, 0.36, 1]

export const TRANSITION_FAST = {
  duration: 0.2,
  ease: EASE_SMOOTH,
}

export const TRANSITION_BASE = {
  duration: 0.28,
  ease: EASE_SMOOTH,
}

export const pageVariants = {
  initial: { opacity: 0, y: 8 },
  animate: {
    opacity: 1,
    y: 0,
    transition: { duration: 0.26, ease: EASE_SMOOTH },
  },
  exit: {
    opacity: 0,
    y: -6,
    transition: { duration: 0.16, ease: EASE_SMOOTH },
  },
}

export const staggerContainer = {
  initial: {},
  animate: {
    transition: {
      staggerChildren: 0.05,
      delayChildren: 0.03,
    },
  },
}

export const fadeUpItem = {
  initial: { opacity: 0, y: 10 },
  animate: {
    opacity: 1,
    y: 0,
    transition: { duration: 0.28, ease: EASE_SMOOTH },
  },
}

export const scrollRevealProps = {
  initial: { opacity: 0, y: 12 },
  whileInView: { opacity: 1, y: 0 },
  viewport: { once: true, amount: 0.15 },
  transition: { duration: 0.3, ease: EASE_SMOOTH },
}

export const modalOverlayVariants = {
  initial: { opacity: 0 },
  animate: { opacity: 1, transition: { duration: 0.2 } },
  exit: { opacity: 0, transition: { duration: 0.15 } },
}

export const modalContentVariants = {
  initial: { opacity: 0, scale: 0.97, y: 6 },
  animate: {
    opacity: 1,
    scale: 1,
    y: 0,
    transition: { duration: 0.22, ease: EASE_SMOOTH },
  },
  exit: {
    opacity: 0,
    scale: 0.97,
    y: 4,
    transition: { duration: 0.15, ease: EASE_SMOOTH },
  },
}

export const toastVariants = {
  initial: { opacity: 0, y: 8, scale: 0.98 },
  animate: { opacity: 1, y: 0, scale: 1, transition: TRANSITION_FAST },
  exit: { opacity: 0, y: 4, scale: 0.98, transition: { duration: 0.15 } },
}

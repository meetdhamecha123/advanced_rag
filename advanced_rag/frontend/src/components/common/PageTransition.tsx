/**
 * PageTransition — wraps page content with Framer Motion fade+slide animation.
 * Used in AppShell around <Outlet /> to animate route changes.
 */

import { motion, AnimatePresence } from 'framer-motion';
import { useLocation } from 'react-router-dom';
import type { ReactNode } from 'react';

const variants = {
  initial: { opacity: 0, y: 10 },
  animate: { opacity: 1, y: 0 },
  exit: { opacity: 0, y: -6 },
};

interface PageTransitionProps {
  children: ReactNode;
}

export default function PageTransition({ children }: PageTransitionProps) {
  const location = useLocation();

  return (
    <AnimatePresence mode="wait" initial={false}>
      <motion.div
        key={location.pathname}
        variants={variants}
        initial="initial"
        animate="animate"
        exit="exit"
        transition={{ duration: 0.18, ease: [0.4, 0, 0.2, 1] }}
        style={{
          flex: 1,           // participate in parent flex column
          display: 'flex',
          flexDirection: 'column',
          minHeight: 0,      // allow shrinking below content height
          width: '100%',
        }}
      >
        {children}
      </motion.div>
    </AnimatePresence>
  );
}

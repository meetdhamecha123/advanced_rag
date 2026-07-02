/**
 * PageTransition — a fast fade-in on route change.
 *
 * We deliberately DON'T use `AnimatePresence mode="wait"`: that plays the old
 * page's EXIT animation before mounting the new one, which — combined with a lazy
 * route chunk loading — makes navigation feel frozen ("stuck on the old page").
 * Keying a single motion.div on the pathname re-mounts + fades in the new page as
 * soon as its chunk is ready, with no blocking exit.
 */

import { motion } from 'framer-motion';
import { useLocation } from 'react-router-dom';
import type { ReactNode } from 'react';

interface PageTransitionProps {
  children: ReactNode;
}

export default function PageTransition({ children }: PageTransitionProps) {
  const location = useLocation();

  return (
    <motion.div
      key={location.pathname}
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      transition={{ duration: 0.12, ease: 'easeOut' }}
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
  );
}

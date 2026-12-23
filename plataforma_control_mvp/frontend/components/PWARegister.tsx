'use client';
import {useEffect} from 'react';

export default function PWARegister() {
  useEffect(() => {
    if (!('serviceWorker' in navigator) || !window.isSecureContext) return;
    // Registration is global; no authenticated data is stored by the worker.
    void navigator.serviceWorker.register('/sw.js', {scope: '/'}).catch(() => {});
  }, []);
  return null;
}

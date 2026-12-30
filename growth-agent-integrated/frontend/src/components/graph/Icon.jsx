import React from 'react'

const paths = {
  book: 'M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14',
  plus: 'M4 12h16M12 4v16',
  minus: 'M4 12h16',
  fit: 'M9 3H3v6m12-6h6v6M3 15v6h6m12-6v6h-6M8 8h8v8H8Z',
  grid: 'M4 4h6v6H4ZM14 4h6v6h-6ZM4 14h6v6H4ZM14 14h6v6h-6Z',
  search: 'M17 10a7 7 0 1 1-14 0a7 7 0 1 1 14 0M15 15l6 6',
  swap: 'M3 8h17l-5-5m6 13H4l5 5',
  close: 'M6 6l12 12M18 6 6 18',
  legend: 'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 11v5m0-9v.4',
  expand: 'M3 9V4h5M16 4h5v5M3 15v5h5M16 20h5v-5',
  back: 'M20 12H4m7-7-7 7 7 7',
  branch: 'M12 20v-6c0-4 4-6 7-6m0 0-3-3m3 3-3 3M12 16c0-5-4-8-8-8m0 0 3-3M4 8l3 3',
  right: 'M9 6l6 6-6 6',
  left: 'M15 6l-6 6 6 6',
}
export function Icon({ name }) {
  return <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true"
    stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.75">
    {name === 'map' ? <>
      <path d="M5 5 11 13 4 20M11 13 20 7M11 13 19 19" />
      <g fill="var(--paper)"><circle cx="5" cy="5" r="2.6" /><circle cx="4" cy="20" r="2" />
        <circle cx="20" cy="7" r="2.5" /></g>
      <circle cx="11" cy="13" r="3.2" fill="currentColor" />
      <circle cx="19" cy="19" r="2.2" stroke="none" fill="var(--settled)" />
    </> : <path d={paths[name]} />}
  </svg>
}

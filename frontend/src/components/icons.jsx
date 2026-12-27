const P = { fill: "none", stroke: "currentColor", strokeWidth: 1.8, strokeLinecap: "round", strokeLinejoin: "round" };
const S = ({ size = 18, children, ...r }) => <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true" {...P} {...r}>{children}</svg>;

export const Twig = (p) => <S {...p}><path d="M5 20c4-1 8-5 9-11m0 0c0-3 1-5 4-6m-4 6c-2-1-5-1-7 1m5 5c2-2 5-3 7-2" /></S>;
export const Send = (p) => <S {...p}><path d="M5 12h13M13 6l6 6-6 6" /></S>;
export const Shield = (p) => <S {...p}><path d="M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6z" /><path d="M9 12l2 2 4-4" /></S>;
export const Check = (p) => <S {...p}><path d="M5 12.5l4.5 4.5L19 7.5" /></S>;
export const Cross = (p) => <S {...p}><path d="M6 6l12 12M18 6L6 18" /></S>;
export const Plus = (p) => <S {...p}><path d="M12 5v14M5 12h14" /></S>;
export const Minus = (p) => <S {...p}><path d="M5 12h14" /></S>;
export const Chevron = (p) => <S {...p}><path d="M9 6l6 6-6 6" /></S>;
export const Bag = (p) => <S {...p}><path d="M6 8h12l-1 12H7z" /><path d="M9 8a3 3 0 016 0" /></S>;
export const Pencil = (p) => <S {...p}><path d="M4 20l4-1 11-11-3-3L5 16z" /></S>;
export const Refresh = (p) => <S {...p}><path d="M20 11a8 8 0 10-2.3 5.7M20 5v6h-6" /></S>;
export const Logout = (p) => <S {...p}><path d="M10 5H5v14h5M15 8l4 4-4 4M19 12H9" /></S>;
export const Bolt = (p) => <S {...p}><path d="M13 3L5 14h6l-1 7 8-11h-6z" /></S>;
export const Spark = (p) => <S {...p}><path d="M12 4l1.8 5.2L19 11l-5.2 1.8L12 18l-1.8-5.2L5 11l5.2-1.8z" /></S>;

export const Chilli = ({ on = true, size = 12 }) => (
  <svg width={size} height={size} viewBox="0 0 16 16" aria-hidden="true" style={{ opacity: on ? 1 : 0.22 }}>
    <path d="M10.5 2.2c1-.2 2 .3 2.3 1.2-.8-.2-1.5.1-1.8.8-.9 3.8-3.8 8.4-9 9.6 3.4-2.8 4.6-6.6 5.1-10 .2-1 2-1.9 3.4-1.6z" fill="#D93A25" />
  </svg>
);

export const VegMark = ({ type }) => {
  const c = type === "veg" ? "#1C8A4F" : type === "egg" ? "#E0A21B" : "#B3261E";
  return (
    <span className="vegmark" style={{ borderColor: c }} title={type === "veg" ? "Vegetarian" : type === "egg" ? "Contains egg" : "Non-vegetarian"}>
      <i style={{ background: c }} />
    </span>
  );
};

export const Mic = (p) => <S {...p}><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5.5 11.5a6.5 6.5 0 0013 0M12 18v3" /></S>;
export const Speaker = ({ muted, ...p }) => <S {...p}><path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z" />{muted ? <path d="M16 9.5l5 5M21 9.5l-5 5" /> : <path d="M15.5 9a4 4 0 010 6M18 6.5a7.5 7.5 0 010 11" />}</S>;

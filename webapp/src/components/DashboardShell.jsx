import { useEffect, useId, useRef, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import PageState from "./PageState";
import useAsyncAction from "../hooks/useAsyncAction";
import { usePlatform } from "../context/PlatformContext";
import * as Popover from "@radix-ui/react-popover";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import Icon from "./Icon";
import "./DashboardShell.css";

function SidebarLogo() {
  const logoId = useId();
  return (
    <svg
      className="shell-logo-image"
      viewBox="157 320 1250 382"
      role="img"
      aria-labelledby={`${logoId}-title ${logoId}-description`}
    >
      <title id={`${logoId}-title`}>FDX</title>
      <desc id={`${logoId}-description`}>FDX face delivery platform logo</desc>
      <defs>
        <filter
          id={`${logoId}-light`}
          x="-10%"
          y="-20%"
          width="120%"
          height="140%"
          colorInterpolationFilters="sRGB"
        >
          <feComponentTransfer in="SourceAlpha" result="clean-alpha">
            <feFuncA type="gamma" amplitude="1" exponent="2" offset="0" />
          </feComponentTransfer>
          <feFlood floodColor="#f5f7ff" result="light-color" />
          <feComposite in="light-color" in2="clean-alpha" operator="in" />
        </filter>
        <clipPath id={`${logoId}-accents`}>
          <rect x="432" y="390" width="45" height="46" rx="11" />
          <rect x="386" y="437" width="44" height="43" rx="11" />
          <rect x="444" y="465" width="93" height="91" rx="18" />
          <rect x="391" y="531" width="43" height="42" rx="10" />
          <rect x="436" y="574" width="44" height="45" rx="10" />
        </clipPath>
      </defs>

      <image
        href="/fdx-logo.png"
        width="1536"
        height="1024"
        filter={`url(#${logoId}-light)`}
      />
      <image
        href="/fdx-logo.png"
        width="1536"
        height="1024"
        clipPath={`url(#${logoId}-accents)`}
      />
    </svg>
  );
}

export default function DashboardShell({ navItems, roleLabel, title }) {
  const { user, logout } = useAuth();
  const { loading, error, refresh, lastUpdated, hasLoaded } = usePlatform();
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const refreshAction = useAsyncAction();
  const logoutAction = useAsyncAction();
  const [navOpen, setNavOpen] = useState(false);
  const [accountOpen, setAccountOpen] = useState(false);
  const mobileNavTrigger = useRef(null);
  const hoverOpenTimer = useRef(null);
  const hoverCloseTimer = useRef(null);
  const openedByHover = useRef(false);
  const normalizedPath = pathname.replace(/\/+$/, "");
  const isOverview = ["/admin", "/collaborator", "/organization"].includes(
    normalizedPath,
  );
  const accountScope =
    user?.organizationName ??
    (user?.role === "super_admin" ? "FDX Platform" : roleLabel);
  const accountRole =
    {
      super_admin: "Super administrator",
      collaborator: "Collaborator",
      org_admin: "Organization administrator",
      staff: "Staff member",
    }[user?.role] ?? roleLabel;

  function clearHoverTimers() {
    window.clearTimeout(hoverOpenTimer.current);
    window.clearTimeout(hoverCloseTimer.current);
  }

  function scheduleAccountOpen(event) {
    if (event.pointerType !== "mouse" || accountOpen) return;
    window.clearTimeout(hoverCloseTimer.current);
    hoverOpenTimer.current = window.setTimeout(() => {
      openedByHover.current = true;
      setAccountOpen(true);
    }, 1000);
  }

  function scheduleAccountClose() {
    window.clearTimeout(hoverOpenTimer.current);
    if (!openedByHover.current) return;
    hoverCloseTimer.current = window.setTimeout(() => {
      openedByHover.current = false;
      setAccountOpen(false);
    }, 160);
  }

  function keepAccountOpen() {
    window.clearTimeout(hoverCloseTimer.current);
  }

  function handleAccountOpenChange(nextOpen) {
    clearHoverTimers();
    openedByHover.current = false;
    setAccountOpen(nextOpen);
  }

  useEffect(() => () => clearHoverTimers(), []);
  useEffect(() => {
    const screen = window.matchMedia("(min-width: 901px)");
    const closeMobileNav = () => {
      if (screen.matches) setNavOpen(false);
    };
    screen.addEventListener("change", closeMobileNav);
    return () => screen.removeEventListener("change", closeMobileNav);
  }, []);

  async function signOut() {
    await logoutAction.run(async () => {
      await logout();
      navigate("/login", { replace: true });
    });
  }

  const sidebar = (
    <>
      <div className="shell-logo">
        <SidebarLogo />
        <span className="shell-logo-role">{roleLabel}</span>
      </div>

      <div className="shell-nav-wrap">
        <p className="shell-nav-label">Menu</p>
        <nav className="shell-nav" aria-label="Main navigation">
          {navItems
            .filter((item) => !item.roles || item.roles.includes(user?.role))
            .map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                onClick={() => setNavOpen(false)}
                className={({ isActive }) =>
                  `shell-nav-item${isActive ? " active" : ""}`
                }
              >
                <Icon name={item.icon} size={17} />
                <span>{item.label}</span>
              </NavLink>
            ))}
        </nav>
      </div>

      <button
        type="button"
        className="shell-logout"
        aria-label="Log out"
        disabled={logoutAction.pending}
        onClick={signOut}
      >
        <Icon name="logout" size={17} />
        <span>Log out</span>
      </button>
    </>
  );
  return (
    <div className="shell-root">
      <a className="skip-link" href="#workspace-content">
        Skip to workspace
      </a>
      <aside className="shell-sidebar desktop-sidebar">{sidebar}</aside>
      <Dialog.Root open={navOpen} onOpenChange={setNavOpen}>
        <Dialog.Portal>
          <Dialog.Overlay className="navigation-backdrop" />
          <Dialog.Content
            className="shell-sidebar open mobile-sidebar"
            aria-describedby={undefined}
            onCloseAutoFocus={(event) => {
              event.preventDefault();
              mobileNavTrigger.current?.focus();
            }}
          >
            <Dialog.Title className="visually-hidden">
              Workspace navigation
            </Dialog.Title>
            {sidebar}
            <Dialog.Close asChild>
              <button
                type="button"
                className="mobile-nav-close"
                aria-label="Close navigation"
              >
                <Icon name="close" size={20} />
              </button>
            </Dialog.Close>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>

      <div className="shell-main">
        <header className="shell-topbar">
          <button
            type="button"
            className="shell-menu"
            ref={mobileNavTrigger}
            onClick={() => setNavOpen((value) => !value)}
            aria-label="Open navigation"
            aria-expanded={navOpen}
          >
            <Icon name={navOpen ? "close" : "menu"} size={20} />
          </button>
          <div>
            <p className="shell-title">{title}</p>
            <p>
              {user?.organizationName ?? "Platform operations and governance"}
            </p>
          </div>

          <div className="shell-topbar-actions">
            <button
              type="button"
              className="btn ghost small workspace-refresh"
              aria-label="Refresh workspace"
              onClick={() =>
                refreshAction.run(() => refresh({ background: true }))
              }
              disabled={loading || refreshAction.pending}
              title={
                lastUpdated
                  ? `Updated ${lastUpdated.toLocaleTimeString()}`
                  : "Refresh workspace"
              }
            >
              <Icon name="processing" size={15} />
              <span>{refreshAction.pending ? "Refreshing…" : "Refresh"}</span>
            </button>
            <Popover.Root
              open={accountOpen}
              onOpenChange={handleAccountOpenChange}
            >
              <Popover.Trigger asChild>
                <button
                  type="button"
                  className="shell-avatar"
                  aria-label="Open account details"
                  onPointerEnter={scheduleAccountOpen}
                  onPointerLeave={scheduleAccountClose}
                >
                  {user?.name?.slice(0, 1) ?? "U"}
                </button>
              </Popover.Trigger>
              <Popover.Portal>
                <Popover.Content
                  className="account-popover"
                  align="end"
                  sideOffset={10}
                  collisionPadding={16}
                  onPointerEnter={keepAccountOpen}
                  onPointerLeave={scheduleAccountClose}
                >
                  <div className="account-popover-head">
                    <span className="account-popover-avatar">
                      {user?.name?.slice(0, 1) ?? "U"}
                    </span>
                    <div>
                      <strong>{user?.name ?? "FDX user"}</strong>
                      <span>{user?.email}</span>
                    </div>
                  </div>
                  <div className="account-popover-details">
                    <div>
                      <span>Role</span>
                      <strong>{accountRole}</strong>
                    </div>
                    <div>
                      <span>Workspace</span>
                      <strong>{accountScope}</strong>
                    </div>
                    <div>
                      <span>Account status</span>
                      <strong className="account-status">
                        {user?.status?.toLowerCase() ?? "active"}
                      </strong>
                    </div>
                  </div>
                  <button
                    type="button"
                    className="account-signout"
                    disabled={logoutAction.pending}
                    onClick={signOut}
                  >
                    <Icon name="logout" size={16} />
                    {logoutAction.pending ? "Signing out…" : "Sign out"}
                  </button>
                  <Popover.Arrow className="account-popover-arrow" />
                </Popover.Content>
              </Popover.Portal>
            </Popover.Root>
          </div>
        </header>

        <main
          id="workspace-content"
          tabIndex={-1}
          className={`shell-content${isOverview ? " shell-content-dashboard" : ""}`}
        >
          {error && hasLoaded ? (
            <div className="notice error" role="alert">
              <span>
                Live update failed. Showing the last loaded data: {error}
              </span>
              <button
                type="button"
                className="btn small"
                onClick={() => refresh({ background: true })}
              >
                Retry
              </button>
            </div>
          ) : null}
          <PageState
            loading={!hasLoaded && !error}
            error={!hasLoaded ? error : ""}
            onRetry={refresh}
          >
            <Outlet />
          </PageState>
        </main>
      </div>
    </div>
  );
}

import {
  ActionIcon,
  Anchor,
  AppShell,
  Badge,
  Burger,
  Group,
  NavLink,
  Stack,
  Text,
  ThemeIcon,
  Tooltip,
  Title,
  useMantineColorScheme,
  useMatches,
} from '@mantine/core';
import { useDisclosure, useLocalStorage } from '@mantine/hooks';
import { NavLink as RouterLink, Outlet, useLocation } from 'react-router';
import { Suspense, useEffect, useRef } from 'react';
import { Loading } from '../shared/ui/Feedback';
export function Layout() {
  const [opened, { toggle, close }] = useDisclosure();
  const [desktopCollapsed, setDesktopCollapsed] = useLocalStorage({
    key: 'infrapulse-desktop-sidebar-collapsed',
    defaultValue: false,
    getInitialValueInEffect: false,
  });
  const navbarCollapsed = useMatches({ base: !opened, sm: false });
  const compact = useMatches({ base: false, sm: desktopCollapsed });
  const mobileToggle = useRef<HTMLButtonElement>(null);
  const main = useRef<HTMLElement>(null);
  const followLink = () => {
    if (opened) {
      close();
      main.current?.focus();
    }
  };
  const { setColorScheme, colorScheme } = useMantineColorScheme();
  const location = useLocation();
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [location.pathname]);
  return (
    <AppShell
      header={{ height: 72 }}
      navbar={{
        width: desktopCollapsed ? 68 : 232,
        breakpoint: 'sm',
        collapsed: { mobile: !opened },
      }}
      padding={{ base: 'md', md: 'xl' }}
    >
      <a className="skip-link" href="#main-content">
        Pular para o conteúdo
      </a>
      <AppShell.Header>
        <Group h="100%" px={{ base: 'md', sm: 'lg' }} justify="space-between" wrap="nowrap">
          <Group gap="sm" wrap="nowrap">
            <Burger
              ref={mobileToggle}
              opened={opened}
              onClick={toggle}
              hiddenFrom="sm"
              size="sm"
              aria-label={opened ? 'Fechar navegação' : 'Abrir navegação'}
              aria-controls="primary-navigation"
              aria-expanded={opened}
            />
            <Burger
              visibleFrom="sm"
              opened={!desktopCollapsed}
              onClick={() => setDesktopCollapsed((value) => !value)}
              size="sm"
              aria-label={desktopCollapsed ? 'Expandir barra lateral' : 'Recolher barra lateral'}
              aria-controls="primary-navigation"
              aria-expanded={!desktopCollapsed}
            />
            <span className="brand-mark" aria-hidden="true">
              ϟ
            </span>
            <Title order={2} size="h3">
              InfraPulse<span className="brand-dot">.</span>
            </Title>
          </Group>
          <Group gap="sm" wrap="nowrap">
            <Badge variant="light" color="gray" visibleFrom="xs">
              API Reliability
            </Badge>
            <ActionIcon
              variant="default"
              size="lg"
              aria-label="Alternar tema"
              onClick={() => setColorScheme(colorScheme === 'dark' ? 'light' : 'dark')}
            >
              {colorScheme === 'dark' ? '☀' : '☾'}
            </ActionIcon>
          </Group>
        </Group>
      </AppShell.Header>
      <AppShell.Navbar
        id="primary-navigation"
        aria-label="Navegação principal"
        p={compact ? 'xs' : 'md'}
        inert={navbarCollapsed}
        aria-hidden={navbarCollapsed || undefined}
        onKeyDown={(event) => {
          if (opened && event.key === 'Escape') {
            close();
            mobileToggle.current?.focus();
          }
        }}
      >
        {!compact && (
          <Text size="xs" c="dimmed" fw={700} tt="uppercase" px="xs" mb="sm">
            Área de trabalho
          </Text>
        )}
        <Stack gap="xs">
          {[
            { to: '/', label: 'Visão geral', icon: '▦' },
            { to: '/services', label: 'Serviços', icon: '▤' },
          ].map(({ to, label, icon }) => (
            <Tooltip key={to} label={label} position="right" disabled={!compact}>
              <NavLink
                component={RouterLink}
                to={to}
                end={to === '/'}
                aria-label={label}
                label={compact ? undefined : label}
                leftSection={
                  <ThemeIcon variant="light" size="sm" aria-hidden="true">
                    {icon}
                  </ThemeIcon>
                }
                active={to === '/' ? location.pathname === '/' : location.pathname.startsWith(to)}
                className={compact ? 'sidebar-link sidebar-link-compact' : 'sidebar-link'}
                onClick={followLink}
              />
            </Tooltip>
          ))}
        </Stack>
        <footer className={compact ? 'sidebar-footer sidebar-footer-compact' : 'sidebar-footer'}>
          <Text size="xs" c="dimmed">
            © {new Date().getFullYear()}
            {!compact && ' InfraPulse'}
          </Text>
          <Anchor
            href="https://www.jacivaldocarvalho.com/"
            aria-label="Jacivaldo Carvalho"
            title={compact ? 'Jacivaldo Carvalho' : undefined}
            underline="always"
            c="teal"
            size="xs"
          >
            {compact ? 'JC' : 'Jacivaldo Carvalho'}
          </Anchor>
        </footer>
      </AppShell.Navbar>
      <AppShell.Main component="div" className="app-main">
        <main ref={main} id="main-content" tabIndex={-1}>
          <Suspense fallback={<Loading />}>
            <Outlet />
          </Suspense>
        </main>
      </AppShell.Main>
    </AppShell>
  );
}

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
  const navbarCollapsed = useMatches({ base: !opened, sm: desktopCollapsed });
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
        width: 232,
        breakpoint: 'sm',
        collapsed: { mobile: !opened, desktop: desktopCollapsed },
      }}
      padding={{ base: 'md', md: 'xl' }}
    >
      <a className="skip-link" href="#main-content">
        Pular para o conteúdo
      </a>
      <AppShell.Header>
        <Group h="100%" px={{ base: 'md', sm: 'lg' }} justify="space-between" wrap="nowrap">
          <Group gap="sm">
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
        p="md"
        inert={navbarCollapsed}
        aria-hidden={navbarCollapsed || undefined}
        onKeyDown={(event) => {
          if (opened && event.key === 'Escape') {
            close();
            mobileToggle.current?.focus();
          }
        }}
      >
        <Text size="xs" c="dimmed" fw={700} tt="uppercase" mb="md">
          Área de trabalho
        </Text>
        <Stack gap={6}>
          <NavLink
            component={RouterLink}
            to="/"
            end
            label="Visão geral"
            leftSection={<span aria-hidden="true">▦</span>}
            active={location.pathname === '/'}
            onClick={followLink}
          />
          <NavLink
            component={RouterLink}
            to="/services"
            label="Serviços"
            leftSection={<span aria-hidden="true">▤</span>}
            active={location.pathname.startsWith('/services')}
            onClick={followLink}
          />
        </Stack>
      </AppShell.Navbar>
      <AppShell.Main component="div" className="app-main">
        <main ref={main} id="main-content" tabIndex={-1}>
          <Suspense fallback={<Loading />}>
            <Outlet />
          </Suspense>
        </main>
        <footer className="app-footer">
          <Group justify="space-between" gap="xs">
            <Text size="sm" c="dimmed">
              © {new Date().getFullYear()} InfraPulse.
            </Text>
            <Text size="sm" c="dimmed">
              Desenvolvido por{' '}
              <Anchor href="https://www.jacivaldocarvalho.com/" underline="always" c="teal">
                Jacivaldo Carvalho
              </Anchor>
            </Text>
          </Group>
        </footer>
      </AppShell.Main>
    </AppShell>
  );
}

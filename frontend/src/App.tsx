import React from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { CartDrawer } from './components/CartDrawer';
import { Navbar } from './components/Navbar';
import { AuthProvider, useAuth } from './context/AuthContext';
import { CartProvider } from './context/CartContext';
import { ThemeProvider } from './context/ThemeContext';
import { AuthPage } from './pages/AuthPage';
import { ExplorePage } from './pages/ExplorePage';
import { GeniePage } from './pages/GeniePage';
import { GroupOrdersPage } from './pages/GroupOrdersPage';
import { LandingPage } from './pages/LandingPage';
import { McpConnectPage } from './pages/McpConnectPage';
import { OrdersPage } from './pages/OrdersPage';
import { ProfilePage } from './pages/ProfilePage';
import { RestaurantDetailPage } from './pages/RestaurantDetailPage';

const AppShell: React.FC = () => {
  const { user, loading } = useAuth();

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#FAFAFA] dark:bg-[#0F1115]">
        <div className="h-10 w-10 animate-spin rounded-full border-4 border-brand-200 border-t-brand-500" />
      </div>
    );
  }

  if (!user) {
    return (
      <Routes>
        <Route path="/" element={<LandingPage />} />
        <Route path="/auth" element={<AuthPage />} />
        <Route path="/mcp-connect" element={<McpConnectPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    );
  }

  return (
    <CartProvider>
      <div className="min-h-screen bg-[#FAFAFA] text-zinc-900 dark:bg-[#0F1115] dark:text-zinc-100">
        <Navbar />
        <main>
          <Routes>
            <Route path="/" element={<ExplorePage />} />
            <Route path="/welcome" element={<LandingPage />} />
            <Route path="/restaurants/:restaurantId" element={<RestaurantDetailPage />} />
            <Route path="/genie" element={<GeniePage />} />
            <Route path="/groups" element={<GroupOrdersPage />} />
            <Route path="/orders" element={<OrdersPage />} />
            <Route path="/mcp-connect" element={<McpConnectPage />} />
            <Route path="/profile" element={<ProfilePage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </main>
        <CartDrawer />
      </div>
    </CartProvider>
  );
};

export const App: React.FC = () => (
  <ThemeProvider>
    <AuthProvider>
      <BrowserRouter>
        <AppShell />
      </BrowserRouter>
    </AuthProvider>
  </ThemeProvider>
);

export default App;

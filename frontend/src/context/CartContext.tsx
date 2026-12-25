import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { api } from '../api/client';
import type { Cart } from '../types/api';
import { useAuth } from './AuthContext';

interface CartContextValue {
  cart: Cart | null;
  drawerOpen: boolean;
  setDrawerOpen: (open: boolean) => void;
  refreshCart: () => Promise<void>;
  setCartDirect: (cart: Cart) => void;
  addItem: (dishId: string, quantity?: number) => Promise<Cart>;
  updateItem: (dishId: string, quantity: number) => Promise<Cart>;
  removeItem: (dishId: string) => Promise<Cart>;
  clearCart: () => Promise<Cart>;
  itemCount: number;
}

const CartContext = createContext<CartContextValue | null>(null);

export const CartProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { user } = useAuth();
  const [cart, setCart] = useState<Cart | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);

  const refreshCart = useCallback(async () => {
    if (!user) {
      setCart(null);
      return;
    }
    try {
      const c = await api.getCart();
      setCart(c);
    } catch {
      // keep existing state on transient error
    }
  }, [user]);

  useEffect(() => {
    void refreshCart();
  }, [refreshCart]);

  const setCartDirect = useCallback((next: Cart) => {
    setCart((prev) => {
      if (prev && next.cart_version < prev.cart_version) return prev;
      return next;
    });
  }, []);

  const addItem = async (dishId: string, quantity = 1) => {
    const c = await api.addCartItem(dishId, quantity);
    setCartDirect(c);
    return c;
  };

  const updateItem = async (dishId: string, quantity: number) => {
    const c = await api.updateCartItem(dishId, quantity);
    setCartDirect(c);
    return c;
  };

  const removeItem = async (dishId: string) => {
    const c = await api.removeCartItem(dishId);
    setCartDirect(c);
    return c;
  };

  const clearCart = async () => {
    const c = await api.clearCart();
    setCartDirect(c);
    return c;
  };

  const itemCount = (cart?.items ?? []).reduce((sum, it) => sum + it.quantity, 0);

  return (
    <CartContext.Provider
      value={{
        cart,
        drawerOpen,
        setDrawerOpen,
        refreshCart,
        setCartDirect,
        addItem,
        updateItem,
        removeItem,
        clearCart,
        itemCount,
      }}
    >
      {children}
    </CartContext.Provider>
  );
};

export function useCart(): CartContextValue {
  const ctx = useContext(CartContext);
  if (!ctx) throw new Error('useCart must be used inside CartProvider');
  return ctx;
}

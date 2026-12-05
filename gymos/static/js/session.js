// Shared session state, filled from GET /api/auth/me or the login response.
export const session = {
  user: null, gym: null, csrf: null, mode: 'production', actingGymId: null, config: null,
  get isAdmin() { return this.user?.role === 'platform_admin'; },
  get hasGym() { return !!this.gym; },
  get isDemo() { return this.mode === 'demo'; },
  set(me) {
    this.user = me.user || null; this.gym = me.gym || null; this.csrf = me.csrf_token || null;
    this.mode = me.mode || 'production'; this.actingGymId = me.acting_gym_id || null;
  },
  clear() { this.user = null; this.gym = null; this.csrf = null; this.actingGymId = null; this.mode = 'production'; },
};

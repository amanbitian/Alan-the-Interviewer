/** Minimal next/router `useRouter` shim on top of react-router. */
import { useNavigate, useParams, useLocation } from 'react-router-dom';

export function useRouter() {
  const navigate = useNavigate();
  const params = useParams();
  const location = useLocation();
  return {
    push: (path: string) => navigate(path),
    replace: (path: string) => navigate(path, { replace: true }),
    back: () => navigate(-1),
    query: params as Record<string, string | undefined>,
    pathname: location.pathname,
  };
}

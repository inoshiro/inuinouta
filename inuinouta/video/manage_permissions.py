from rest_framework.permissions import BasePermission


class HasModelPermissions(BasePermission):
    """Require an authenticated user holding every permission in `view.required_permissions`.

    A view without `required_permissions` is denied.
    """

    def has_permission(self, request, view):
        required = getattr(view, "required_permissions", None)
        if not required:
            return False
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.has_perms(required)
        )

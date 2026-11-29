from rest_framework.exceptions import ValidationError
from rest_framework.filters import BaseFilterBackend
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response


class PerPagePagination(PageNumberPagination):
    """`per_page` が指定されたときだけページネーションする（未指定は全件）。"""

    page_size = None
    page_size_query_param = "per_page"
    max_page_size = None

    def get_meta(self):
        return {
            "page": self.page.number,
            "per_page": self.page.paginator.per_page,
            "total_results": self.page.paginator.count,
            "total_pages": self.page.paginator.num_pages,
        }


class SortFilter(BaseFilterBackend):
    """`sort[]=-video.published_at` 形式の並び替え。ビューの `sort_fields` に載せたものだけ許可する。"""

    def filter_queryset(self, request, queryset, view):
        params = request.query_params.getlist("sort[]")
        if not params:
            return queryset
        allowed = set(getattr(view, "sort_fields", ()))
        ordering = []
        for param in params:
            field = param.lstrip("-")
            if field not in allowed:
                raise ValidationError({"sort[]": f'"{field}" is not a valid sort field.'})
            ordering.append(param.replace(".", "__"))
        # ページ境界を安定させるため pk を最後に足す
        return queryset.order_by(*ordering, "pk")


class EnvelopeMixin:
    """レスポンスを `{<list_key>: [...], meta?}` / `{<detail_key>: {...}}` 形式で返す。"""

    list_key = None
    detail_key = None
    pagination_class = PerPagePagination
    filter_backends = [SortFilter]

    def list(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(queryset)
        if page is not None:
            serializer = self.get_serializer(page, many=True)
            return Response(
                {self.list_key: serializer.data, "meta": self.paginator.get_meta()}
            )
        serializer = self.get_serializer(queryset, many=True)
        return Response({self.list_key: serializer.data})

    def retrieve(self, request, *args, **kwargs):
        serializer = self.get_serializer(self.get_object())
        return Response({self.detail_key: serializer.data})

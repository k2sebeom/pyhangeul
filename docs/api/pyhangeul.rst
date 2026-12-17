pyhangeul
=========

.. module:: pyhangeul

여는 함수와 변환. ``open``\과 ``new``\는 형식에 따라 :class:`~pyhangeul.hwpx.document.HwpxDocument`
또는 :class:`~pyhangeul.hwp5.document.Hwp5Document`\를 돌려준다. 두 클래스의 API는 같다.

.. autofunction:: pyhangeul.open
.. autofunction:: pyhangeul.new
.. autofunction:: pyhangeul.convert
.. autofunction:: pyhangeul.extract_text
.. autofunction:: pyhangeul.detect_format
.. autofunction:: pyhangeul.use_fonts

.. autoclass:: pyhangeul.Format
   :members:
   :undoc-members:

.. autoclass:: pyhangeul.conversion.Conversion
